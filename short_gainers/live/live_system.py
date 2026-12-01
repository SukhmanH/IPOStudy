"""
live_system.py -- daily PAPER-trading run of the Day-2 Opening Fade (../STRATEGY.md).
It never places orders and never contacts a broker.

    python short_gainers/live/live_system.py daily    # settle today's paper trades, then scan
    python short_gainers/live/live_system.py scan     # only build the next short list
    python short_gainers/live/live_system.py settle   # only settle trades whose day has closed

Run it after 4:15 pm ET.  Files (committed to git):
    live/signals/<signal_date>.csv   short list built after that day's close (all top-10 rows,
                                     each marked SHORT or the reason it was crossed off)
    live/paper_ledger.csv            one row per planned short, filled in once its day closes
    live/equity.csv                  paper equity: A = cover at the close, B = cover at 10:30
    live/STATUS.md                   tomorrow's list and results so far (the daily message)

Same data sources and definitions as the backtest: Nasdaq screener (prefilter only),
Yahoo daily + hourly bars (all filters, fills), Nasdaq earnings calendar.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
import yfinance as yf

LIVE = Path(__file__).resolve().parent
sys.path.insert(0, str(LIVE.parent / "src"))
from build_universe import classify, to_yahoo  # noqa: E402

SIG = LIVE / "signals"
SIG.mkdir(parents=True, exist_ok=True)
LEDGER, EQUITY, STATUS = LIVE / "paper_ledger.csv", LIVE / "equity.csv", LIVE / "STATUS.md"
ET = ZoneInfo("America/New_York")
HDRS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
START_EQUITY, FRAC, SLIP = 10_000.0, 0.03, 0.0025
SEC_FEE, TAF_PER_SHARE, TAF_MAX, USD_FEE_MONTH = 27.80 / 1e6, 0.000166, 8.30, 7.20
yf.set_tz_cache_location(str(LIVE / ".yf_cache"))


# ----------------------------------------------------------------------------- helpers
def sessions(n_days: int = 15) -> list[pd.Timestamp]:
    """Completed NYSE sessions (SPY daily bars), dropping today's bar before 4:15 pm ET."""
    s = yf.download("SPY", period=f"{n_days}d", interval="1d", auto_adjust=False, progress=False)
    days = [pd.Timestamp(d).normalize() for d in s.index]
    now = datetime.now(ET)
    if days and days[-1].date() == now.date() and (now.hour, now.minute) < (16, 15):
        days = days[:-1]
    return days


def earnings_symbols(day: pd.Timestamp) -> set[str]:
    for attempt in range(4):
        try:
            r = requests.get(f"https://api.nasdaq.com/api/calendar/earnings?date={day:%Y-%m-%d}", headers=HDRS, timeout=30)
            rows = ((r.json().get("data") or {}).get("rows")) or []
            return {x.get("symbol") for x in rows}
        except Exception:
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"earnings calendar unavailable for {day:%Y-%m-%d}")


def screener() -> pd.DataFrame:
    r = requests.get("https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=25000&download=true",
                     headers=HDRS, timeout=60)
    df = pd.DataFrame(r.json()["data"]["rows"])
    df["name"], df["industry"] = df["name"].fillna(""), df["industry"].fillna("")
    df["kind"] = [classify(s, n, i) for s, n, i in zip(df["symbol"], df["name"], df["industry"])]
    df["pct"] = pd.to_numeric(df["pctchange"].astype(str).str.rstrip("%"), errors="coerce")
    df["px"] = pd.to_numeric(df["lastsale"].astype(str).str.lstrip("$"), errors="coerce")
    df["vol"] = pd.to_numeric(df["volume"], errors="coerce")
    return df


def daily_bars(tickers: list[str], period: str = "1y") -> dict[str, pd.DataFrame]:
    if not tickers:
        return {}
    d = yf.download(tickers, period=period, interval="1d", auto_adjust=False, actions=True,
                    group_by="ticker", threads=True, progress=False)
    out = {}
    for t in tickers:
        try:
            x = (d[t] if isinstance(d.columns, pd.MultiIndex) else d).dropna(subset=["Close"])
        except KeyError:
            continue
        if len(x):
            x.index = pd.DatetimeIndex(x.index).tz_localize(None).normalize()
            out[t] = x
    return out


def hourly_bars(tickers: list[str], day: pd.Timestamp) -> dict[str, pd.DataFrame]:
    if not tickers:
        return {}
    h = yf.download(tickers, start=day.strftime("%Y-%m-%d"), end=(day + timedelta(days=1)).strftime("%Y-%m-%d"),
                    interval="1h", auto_adjust=False, prepost=False, group_by="ticker", threads=True, progress=False)
    out = {}
    for t in tickers:
        try:
            x = (h[t] if isinstance(h.columns, pd.MultiIndex) else h).dropna(subset=["Close"])
        except KeyError:
            continue
        if len(x):
            x.index = pd.DatetimeIndex(x.index).tz_convert(ET).tz_localize(None)
            out[t] = x
    return out


# ----------------------------------------------------------------------------- scan
def scan(day: pd.Timestamp, prev_day: pd.Timestamp, pre: pd.DataFrame | None = None,
         earn: set[str] | None = None) -> pd.DataFrame:
    """pre: optional candidate list (symbol, name); default is today's Nasdaq screener."""
    if pre is None:
        sc = screener()
        pre = sc[(sc["kind"] == "kept") & (sc["pct"] >= 8) & (sc["px"] >= 4.5) & (sc["px"] * sc["vol"] >= 5e6)].copy()
    pre = pre.copy()
    pre["yahoo"] = pre["symbol"].map(to_yahoo)
    bars = daily_bars(list(pre["yahoo"]), period="2y")
    rows = []
    for s in pre.itertuples():
        x = bars.get(s.yahoo)
        if x is None or day not in x.index:
            continue
        x = x.loc[:day]
        if len(x) < 2:
            continue
        ratio = x["Stock Splits"].where(x["Stock Splits"] > 0, 1.0).fillna(1.0)
        sf = ratio[::-1].cumprod()[::-1] / ratio                     # splits after each date
        c, c1 = float(x["Close"].iloc[-1]), float(x["Close"].iloc[-2])
        v = float(x["Volume"].iloc[-1])
        vol20 = float(x["Volume"].iloc[-21:-1].mean()) if len(x) >= 21 else np.nan
        gain = c / c1 - 1
        rvol = v / vol20 if vol20 and vol20 > 0 else np.nan
        reason = ""
        if len(x) < 61:
            reason = "listed under 60 days"
        elif x.index[-2] != prev_day:
            reason = "did not trade the previous session"
        elif (ratio.iloc[-3:] != 1.0).any():
            reason = "split in the last 3 sessions"
        elif gain >= 1.0 and not (rvol >= 1.5):
            reason = "probable data error"
        rows.append({"symbol": s.symbol, "yahoo": s.yahoo, "name": s.name[:60], "gain": gain, "close": c,
                     "raw_close": c * float(sf.iloc[-1]), "raw_prev_close": c1 * float(sf.iloc[-2]),
                     "dollar_volume": c * v, "rvol": rvol, "pre_reason": reason})
    cand = pd.DataFrame(rows)
    if cand.empty:
        return cand
    cand.to_csv(SIG / f"{day:%Y-%m-%d}_candidates.csv", index=False) if pre_is_live(pre) else None
    elig = cand[(cand["pre_reason"] == "") & (cand["gain"] >= 0.10) & (cand["raw_close"] >= 5) &
                (cand["dollar_volume"] >= 10e6)].sort_values(["gain", "dollar_volume"], ascending=False)
    top = elig.head(10).copy()
    top.insert(0, "rank", range(1, len(top) + 1))
    earn = earn if earn is not None else (earnings_symbols(day) | earnings_symbols(prev_day))
    top["status"] = np.select([top["symbol"].isin(earn), top["raw_prev_close"] < 5],
                              ["crossed off: earnings report", "crossed off: prior close under $5"], default="SHORT")
    top.insert(0, "signal_date", day.strftime("%Y-%m-%d"))
    return top


def pre_is_live(pre: pd.DataFrame) -> bool:
    return "kind" in pre.columns


# ----------------------------------------------------------------------------- ledger / settle
def load_equity() -> pd.DataFrame:
    if EQUITY.exists():
        return pd.read_csv(EQUITY, parse_dates=["date"])
    return pd.DataFrame(columns=["date", "equity_A", "equity_B", "trades"])


def current_equity(eq: pd.DataFrame) -> tuple[float, float]:
    if eq.empty:
        return START_EQUITY, START_EQUITY
    return float(eq["equity_A"].iloc[-1]), float(eq["equity_B"].iloc[-1])


def settle(all_days: list[pd.Timestamp]) -> list[str]:
    notes = []
    led = pd.read_csv(LEDGER) if LEDGER.exists() else pd.DataFrame()
    eq = load_equity()
    done = set(led["signal_date"]) if len(led) else set()
    for f in sorted(SIG.glob("*.csv")):
        if "_" in f.stem:  # skip *_candidates.csv
            continue
        sdate = pd.Timestamp(f.stem)
        if f.stem in done:
            continue
        later = [d for d in all_days if d > sdate]
        if not later:
            continue                                            # its trade day has not closed yet
        tday = later[0]
        sig = pd.read_csv(f)
        shorts = sig[sig["status"] == "SHORT"]
        eqA, eqB = current_equity(eq)
        if len(eq) and pd.Timestamp(eq["date"].iloc[-1]).month != tday.month:
            eqA, eqB = eqA - USD_FEE_MONTH, eqB - USD_FEE_MONTH
        sizeA, sizeB = FRAC * eqA, FRAC * eqB
        dbars = daily_bars(list(shorts["yahoo"]), period="1mo")
        hbars = hourly_bars(list(shorts["yahoo"]), tday)
        rows, pnlA, pnlB, n = [], 0.0, 0.0, 0
        for s in shorts.itertuples():
            r = {"signal_date": f.stem, "trade_date": tday.strftime("%Y-%m-%d"), "symbol": s.symbol,
                 "signal_gain": s.gain, "signal_close": s.close}
            x = dbars.get(s.yahoo)
            if x is None or tday not in x.index:
                rows.append({**r, "result": "no data for trade day"})
                continue
            o, c, hi, lo = (float(x.loc[tday, k]) for k in ["Open", "Close", "High", "Low"])
            sf = float(x["Stock Splits"].loc[tday:].replace(0, 1.0).iloc[1:].prod()) if len(x.loc[tday:]) > 1 else 1.0
            if o * sf < 5:
                rows.append({**r, "open": o, "result": "skipped: opened under $5"})
                continue
            if o <= 0.90 * s.close:
                rows.append({**r, "open": o, "result": "skipped: opened 10%+ down (short-sale restriction)"})
                continue
            rA = 1 - c / o
            shares = sizeA / (o * sf)
            fA = sizeA * SEC_FEE + min(TAF_MAX, TAF_PER_SHARE * shares)
            pA = sizeA * (rA - SLIP) - fA
            hb = hbars.get(s.yahoo)
            rB = pB = np.nan
            p1030 = first = np.nan
            if hb is not None and len(hb):
                hb = hb[hb.index.normalize() == tday]
                ok = len(hb) and hb["High"].max() <= hi * 1.02 and hb["Low"].min() >= lo * 0.98
                b0 = hb[hb.index.strftime("%H:%M") == "09:30"]
                if ok and len(b0):
                    first, p1030 = float(b0["Open"].iloc[0]), float(b0["Close"].iloc[0])
                    rB = 1 - p1030 / first
                    pB = sizeB * (rB - SLIP) - (sizeB * SEC_FEE + min(TAF_MAX, TAF_PER_SHARE * sizeB / (first * sf)))
            pnlA += pA
            pnlB += 0.0 if np.isnan(pB) else pB
            n += 1
            rows.append({**r, "open": o, "price_1030": p1030, "close": c, "day_high": hi,
                         "return_A_close": rA, "pnl_A": pA, "return_B_1030": rB, "pnl_B": pB,
                         "result": "settled" + ("" if not np.isnan(pB) else " (A only: no clean hourly data)")})
        if shorts.empty:
            rows.append({"signal_date": f.stem, "trade_date": tday.strftime("%Y-%m-%d"), "symbol": "",
                         "result": "no shorts that day"})
        led = pd.concat([led, pd.DataFrame(rows)], ignore_index=True)
        eq = pd.concat([eq, pd.DataFrame([{"date": tday, "equity_A": eqA + pnlA, "equity_B": eqB + pnlB,
                                           "trades": n}])], ignore_index=True)
        notes.append(f"{tday:%Y-%m-%d}: {n} paper shorts settled, A {pnlA:+,.2f} USD, B {pnlB:+,.2f} USD")
    if len(led):
        led.to_csv(LEDGER, index=False)
        eq.to_csv(EQUITY, index=False)
    return notes


# ----------------------------------------------------------------------------- status
def write_status(top: pd.DataFrame | None, day: pd.Timestamp | None, notes: list[str]) -> str:
    eq = load_equity()
    eqA, eqB = current_equity(eq)
    led = pd.read_csv(LEDGER) if LEDGER.exists() else pd.DataFrame()
    st = led[led.get("result", pd.Series(dtype=str)).astype(str).str.startswith("settled")] if len(led) else led
    lines = ["# Day-2 Opening Fade: paper trading", "",
             f"Updated {datetime.now(ET):%Y-%m-%d %H:%M} ET. **Paper only.** No orders are placed anywhere.", ""]
    if top is not None and day is not None:
        lines += [f"## Short list for the session after {day:%a %b %d, %Y}", ""]
        shorts = top[top["status"] == "SHORT"]
        if shorts.empty:
            lines += ["No shorts: no stock passed every rule.", ""]
        else:
            lines += ["Short at the 9:30 open; skip if it opens under $5 or 10%+ below yesterday's close.",
                      "Cover at 10:30 (B) or at the close (A). Size: 3% of the account per name.", "",
                      "| # | Ticker | Name | Gain | Close | $ traded | Paper size (B) |", "|---|---|---|---|---|---|---|"]
            for r in shorts.itertuples():
                lines.append(f"| {r.rank} | {r.symbol} | {r.name} | {r.gain:+.1%} | ${r.close:,.2f} | "
                             f"${r.dollar_volume / 1e6:,.0f}M | ${FRAC * eqB:,.0f} |")
            lines.append("")
        off = top[top["status"] != "SHORT"]
        if len(off):
            lines += ["Crossed off: " + "; ".join(f"{r.symbol} ({r.status.replace('crossed off: ', '')})"
                                                   for r in off.itertuples()), ""]
    lines += ["## Paper results so far", ""]
    if st.empty:
        lines += [f"No settled trades yet. Paper account starts at ${START_EQUITY:,.0f} for each variant.", ""]
    else:
        wins_b = (pd.to_numeric(st["pnl_B"], errors="coerce") > 0).mean()
        lines += [f"| Variant | Equity | Return | Trades | Winners |", "|---|---|---|---|---|",
                  f"| B: cover at 10:30 | ${eqB:,.2f} | {eqB / START_EQUITY - 1:+.2%} | {len(st)} | {wins_b:.0%} |",
                  f"| A: cover at the close | ${eqA:,.2f} | {eqA / START_EQUITY - 1:+.2%} | {len(st)} | "
                  f"{(pd.to_numeric(st['pnl_A'], errors='coerce') > 0).mean():.0%} |", ""]
        lines += ["Last settled trades:", "", "| Trade day | Ticker | Open | 10:30 | Close | B | A |", "|---|---|---|---|---|---|---|"]
        for r in st.tail(10).itertuples():
            lines.append(f"| {r.trade_date} | {r.symbol} | ${r.open:,.2f} | "
                         f"{'—' if pd.isna(r.price_1030) else f'${r.price_1030:,.2f}'} | ${r.close:,.2f} | "
                         f"{'—' if pd.isna(r.pnl_B) else f'{r.pnl_B:+,.2f}'} | {r.pnl_A:+,.2f} |")
        lines.append("")
    if notes:
        lines += ["Today: " + "; ".join(notes), ""]
    lines += ["Before trading real money: confirm Wealthsimple can borrow each name (locate), trade from the",
              "USD account (the CAD account's 1.5% fee per order erases the edge), and record your real fills.", ""]
    STATUS.write_text("\n".join(lines))
    return "\n".join(lines)


def main(cmd: str) -> None:
    days = sessions()
    day, prev_day = days[-1], days[-2]
    notes = settle(days) if cmd in ("daily", "settle") else []
    top = None
    if cmd in ("daily", "scan"):
        out = SIG / f"{day:%Y-%m-%d}.csv"
        if out.exists():
            top = pd.read_csv(out)
        else:
            top = scan(day, prev_day)
            if top is None or top.empty:
                top = pd.DataFrame(columns=["signal_date", "rank", "symbol", "yahoo", "name", "gain", "close",
                                            "raw_close", "raw_prev_close", "dollar_volume", "rvol", "pre_reason", "status"])
            top.to_csv(out, index=False)
    print(write_status(top, day if cmd != "settle" else None, notes))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "daily")
