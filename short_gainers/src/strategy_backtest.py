"""
strategy_backtest.py -- the "Day-2 Opening Fade" strategy (STRATEGY.md), simulated as a
Wealthsimple USD margin account in dollars with compounding.

Rules (fixed in STRATEGY.md before this script was run):
  Signal (after the close of day t): the day's top-10 gainers among U5-eligible stocks
    (gain >= +10%, traded close >= $5, >= $10M traded, >= 60 days listed; main-study
    definitions), then drop names with an earnings report dated t-1 or t and names whose
    traded close on t-1 was under $5.
  Entry: short at the open of t+1.  Skip if the open is under $5, or 10%+ below the prior
    close (the short-sale restriction would be in force).
  Exit:  variant A covers at the close of t+1 (16 years of daily data);
         variant B covers at 10:30 ET (hourly data, 2023-12-29 to 2026-11-25).
  Size:  3% of account equity per position (max 10 positions = 30% gross short).
  Costs: Wealthsimple USD account: $0 commission, no FX on trades, USD-account fee
    $10 CAD/month (~US$7.20; free on Premium/Generation), one-time CAD->USD conversion at
    the account's tier.  SEC fee $27.80 per $1M sold and FINRA TAF $0.000166/share sold
    (max $8.30) on the short sale.  Slippage 0.25% per round trip (0.10% / 0.50% sensitivities).
    No borrow fee (no overnight position).

Out: results/strategy_*.csv, results/strategy_summary.json, figs/fig8_strategy_equity.png
Run: python short_gainers/src/strategy_backtest.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parents[1]
DATA, RES, FIGS = HERE / "data", HERE / "results", HERE / "figs"
sys.path.insert(0, str(HERE / "src"))

START_EQUITY = 10_000.0
FRAC = 0.03
SLIP = 0.0025
SEC_FEE = 27.80 / 1e6
TAF_PER_SHARE, TAF_MAX = 0.000166, 8.30
USD_FEE_MONTH = 7.20
FX_INIT = 0.01          # CAD->USD conversion of ~CAD 14k lands in the 1% tier ($10k-25k)
HOURLY_START = pd.Timestamp("2023-12-29")


# ----------------------------------------------------------------------------- events
def daily_events() -> pd.DataFrame:
    ev = pd.read_parquet(DATA / "events.parquet")
    e = ev[(ev["excl_reason"] == "eligible") & (ev["universe"] == "U5") & (ev["rank"] <= 10) &
           ev["tradeable_t1"].astype(bool) & ev["oc1"].notna()].copy()
    for c in ["ret", "raw_close", "on1", "oc1", "hi1", "earnings", "spy_above200", "rank"]:
        e[c] = e[c].astype(float)
    e["raw_prev_close"] = e["raw_close"] / (1 + e["ret"])
    e["raw_open"] = e["raw_close"] * (1 + e["on1"])
    e["skip"] = np.select([e["earnings"] == 1.0, e["raw_prev_close"] < 5, e["raw_open"] < 5, e["on1"] <= -0.10],
                          ["earnings", "prior_close_under_5", "open_under_5", "ssr_gap_down"], default="")
    e["trade_date"] = pd.to_datetime(e["date_n1"])
    return e


def hourly_exits(e: pd.DataFrame) -> pd.DataFrame:
    """First print, 10:30 price, first-hour high and last print on the trade day, from the
    hourly cache, on hourly/daily-consistent days only (see INTRADAY.md)."""
    import intraday_analysis as ia
    d = ia.load_daily().set_index(["ticker", "date"])
    w = e[e["trade_date"] >= HOURLY_START + pd.Timedelta(days=1)][["ticker", "trade_date"]]
    pairs = set(zip(w["ticker"], w["trade_date"]))
    W = ia.hourly_for(pairs, set(w["ticker"]) | {"SPY"})
    hh, hl = W["high"].max(axis=1), W["low"].min(axis=1)
    cons = (hh <= d["high"].reindex(W.index) * 1.02) & (hl >= d["low"].reindex(W.index) * 0.98)
    out = pd.DataFrame({
        "h_open": W["open"]["09:30"], "h_1030": W["close"]["09:30"], "h_high1": W["high"]["09:30"],
        "h_last": W["close"]["15:30"].where(W["close"]["15:30"].notna(), d["close"].reindex(W.index)),
        "cons": cons.fillna(False).astype(bool)})
    out.index = out.index.set_names(["ticker", "trade_date"])
    return out.reset_index()


# ----------------------------------------------------------------------------- simulation
def simulate(tr: pd.DataFrame, days: pd.DatetimeIndex, frac: float = FRAC, slip: float = SLIP,
             usd_fee: float = USD_FEE_MONTH, fx_init: float = FX_INIT, start: float = START_EQUITY) -> tuple[pd.DataFrame, pd.DataFrame]:
    """tr: one row per trade with trade_date, r (gross short return), raw_open, rank."""
    tr = tr.sort_values(["trade_date", "rank"])
    by_day = {d: g for d, g in tr.groupby("trade_date")}
    eq = start * (1 - fx_init)
    rows, trades = [], []
    last_month = None
    for d in days:
        if last_month is not None and d.month != last_month:
            eq -= usd_fee
        last_month = d.month
        g = by_day.get(d)
        pnl = 0.0
        if g is not None:
            size = frac * eq
            for t in g.head(10).itertuples():
                shares = size / t.raw_open
                fees = size * SEC_FEE + min(TAF_MAX, TAF_PER_SHARE * shares)
                p = size * (t.r - slip) - fees
                pnl += p
                trades.append({"trade_date": d, "ticker": t.ticker, "size": size, "gross_r": t.r, "pnl": p})
        eq += pnl
        rows.append({"date": d, "equity": eq, "pnl": pnl, "n": 0 if g is None else min(10, len(g))})
    return pd.DataFrame(rows).set_index("date"), pd.DataFrame(trades)


def stats(curve: pd.DataFrame, trades: pd.DataFrame, start: float = START_EQUITY) -> dict:
    eq = curve["equity"]
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    dd = eq / eq.cummax() - 1
    ret = eq.pct_change().fillna(eq.iloc[0] / start - 1)
    tp = trades["pnl"] if len(trades) else pd.Series(dtype=float)
    return {"start": str(eq.index[0].date()), "end": str(eq.index[-1].date()), "final_equity": eq.iloc[-1],
            "total_return": eq.iloc[-1] / start - 1, "cagr": (eq.iloc[-1] / start) ** (1 / yrs) - 1 if yrs > 0 else np.nan,
            "max_drawdown": dd.min(), "max_dd_date": str(dd.idxmin().date()),
            "worst_day_pct": ret.min(), "worst_day_date": str(ret.idxmin().date()), "best_day_pct": ret.max(),
            "sharpe": ret.mean() / ret.std() * np.sqrt(252) if ret.std() > 0 else np.nan,
            "trades": int(len(tp)), "win_rate": float((tp > 0).mean()) if len(tp) else np.nan,
            "avg_net_per_trade_pct": float((tp / trades["size"]).mean()) if len(tp) else np.nan,
            "profit_factor": float(tp[tp > 0].sum() / -tp[tp < 0].sum()) if (tp < 0).any() else np.nan,
            "days_traded_share": float((curve["n"] > 0).mean())}


def per_year(curve: pd.DataFrame) -> pd.Series:
    eq = curve["equity"]
    ye = eq.groupby(eq.index.year).last()
    prev = ye.shift(1)
    prev.iloc[0] = START_EQUITY
    return ye / prev - 1


# ----------------------------------------------------------------------------- main
def main() -> None:
    e = daily_events()
    mkt = pd.read_csv(DATA / "market_daily.csv", parse_dates=["date"]).set_index("date")
    cal = mkt.index
    trades_all = e[e["skip"] == ""].copy()
    skipped = e["skip"].value_counts().to_dict()

    # variant A: open -> close (official), unhedged short
    A = trades_all.assign(r=-trades_all["oc1"])
    days_full = cal[(cal >= A["trade_date"].min()) & (cal <= A["trade_date"].max())]
    results, curves = {}, {}
    for name, frac, slip in [("A_close_base", FRAC, SLIP), ("A_close_slip0.10", FRAC, 0.0010),
                             ("A_close_slip0.50", FRAC, 0.0050), ("A_close_size2pct", 0.02, SLIP),
                             ("A_close_size5pct", 0.05, SLIP)]:
        c, t = simulate(A, days_full, frac=frac, slip=slip)
        results[name] = stats(c, t)
        curves[name] = c
    # variant A with a +25% disaster stop (buy-stop filled at the level +1%)
    As = trades_all.assign(r=np.where(trades_all["hi1"] >= 0.25, -0.26, -trades_all["oc1"]))
    c, t = simulate(As, days_full)
    results["A_close_stop25"] = stats(c, t)
    # variant A since 2019 (validation era only)
    d19 = days_full[days_full >= pd.Timestamp("2019-01-02")]
    c, t = simulate(A[A["trade_date"] >= d19[0]], d19)
    results["A_close_base_from2019"] = stats(c, t)
    curves["A_close_base_from2019"] = c

    # variant B: open (first print) -> 10:30, hourly window; plus A in the same window and series
    hx = hourly_exits(trades_all)
    B = trades_all.merge(hx, on=["ticker", "trade_date"], how="inner")
    B = B[B["cons"] & B["h_open"].notna() & B["h_1030"].notna()]
    hourly_days = cal[(cal >= B["trade_date"].min()) & (cal <= B["trade_date"].max())]
    B1 = B.assign(r=-(B["h_1030"] / B["h_open"] - 1))
    B2 = B[B["h_last"].notna()].assign(r=lambda x: -(x["h_last"] / x["h_open"] - 1))
    B3 = B.assign(r=np.where(B["h_high1"] / B["h_open"] - 1 >= 0.25, -0.26, -(B["h_1030"] / B["h_open"] - 1)))
    Aw = A[(A["trade_date"] >= hourly_days[0]) & (A["trade_date"] <= hourly_days[-1])]
    for name, tr, slip in [("B_1030_base", B1, SLIP), ("B_1030_slip0.10", B1, 0.0010), ("B_1030_slip0.50", B1, 0.0050),
                           ("B_1030_stop25", B3, SLIP), ("B_window_cover_close_hourly", B2, SLIP),
                           ("A_window_cover_close_official", Aw, SLIP)]:
        c, t = simulate(tr, hourly_days, slip=slip)
        results[name] = stats(c, t)
        curves[name] = c
    # ex-ante "CAD account" illustration: 1.5% FX on each of the two orders
    c, t = simulate(B1, hourly_days, slip=SLIP + 0.03)
    results["B_1030_if_CAD_account_fx"] = stats(c, t)

    R = pd.DataFrame(results).T
    R.to_csv(RES / "strategy_scenarios.csv")
    py = pd.DataFrame({"A_close_base": per_year(curves["A_close_base"])})
    py.index.name = "year"
    py.to_csv(RES / "strategy_per_year_A.csv")
    pyb = pd.DataFrame({k: per_year(curves[k]) for k in ["B_1030_base", "A_window_cover_close_official"]})
    pyb.index.name = "year"
    pyb.to_csv(RES / "strategy_per_year_hourly_window.csv")
    eqc = pd.DataFrame({k: v["equity"] for k, v in curves.items()})
    eqc.index.name = "date"
    eqc.to_csv(RES / "strategy_equity_curves.csv")
    summary = {"rules": "see STRATEGY.md", "skipped_events": skipped, "start_equity": START_EQUITY,
               "events_traded_A": int(len(A)), "events_traded_B": int(len(B1)),
               "scenarios": {k: {kk: (float(vv) if isinstance(vv, (int, float, np.floating)) else vv)
                                 for kk, vv in v.items()} for k, v in results.items()}}
    (RES / "strategy_summary.json").write_text(json.dumps(summary, indent=2, default=float))
    pd.set_option("display.width", 250)
    show = ["start", "end", "final_equity", "total_return", "cagr", "max_drawdown", "worst_day_pct", "sharpe",
            "trades", "win_rate", "avg_net_per_trade_pct", "profit_factor"]
    print("skipped:", skipped)
    print(R[show].to_string(float_format=lambda v: f"{v:,.4f}"))
    print(py.T.round(3).to_string())
    print(pyb.T.round(3).to_string())
    make_fig(curves)


def make_fig(curves: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.dates  # noqa: F401
    SURF, INK, INK2, MUTED, GRID, BASE_ = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
    C1, C2, C3 = "#2a78d6", "#eb6834", "#1baf7a"
    plt.rcParams.update({"figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
                         "axes.edgecolor": BASE_, "xtick.color": MUTED, "ytick.color": MUTED, "axes.labelcolor": INK2,
                         "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.spines.left": False, "legend.frameon": False,
                         "axes.titlelocation": "left", "axes.titlesize": 10.5, "font.size": 9.5})
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.6))
    money = matplotlib.ticker.FuncFormatter(lambda v, _: f"${v:,.0f}")
    ax = axes[0]
    for k, col, lab in [("A_close_base", C1, "Cover at the close, 3% per trade"),
                        ("A_close_slip0.50", C2, "Same, with 0.50% slippage"),
                        ("A_close_size2pct", C3, "Same, 2% per trade")]:
        s = curves[k]["equity"]
        ax.plot(s.index, s.values, color=col, lw=2, label=lab)
        ax.annotate(f"${s.iloc[-1]:,.0f}", (s.index[-1], s.iloc[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=8.5, color=INK2)
    ax.set_yscale("log")
    ax.set_yticks([5_000, 7_500, 10_000, 15_000, 20_000, 30_000, 45_000])
    ax.yaxis.set_major_formatter(money)
    ax.yaxis.set_minor_formatter(matplotlib.ticker.NullFormatter())
    ax.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.set_title("$10,000 USD account, 2010–2026 (variant A)", color=INK)
    ax.legend(loc="upper left", fontsize=8.5)
    ax = axes[1]
    for k, col, lab in [("B_1030_base", C1, "Cover at 10:30"), ("A_window_cover_close_official", C2, "Cover at the close")]:
        s = curves[k]["equity"]
        ax.plot(s.index, s.values, color=col, lw=2, label=lab)
        ax.annotate(f"${s.iloc[-1]:,.0f}", (s.index[-1], s.iloc[-1]), xytext=(6, 0), textcoords="offset points",
                    va="center", fontsize=8.5, color=INK2)
    ax.yaxis.set_major_formatter(money)
    ax.xaxis.set_major_locator(matplotlib.dates.MonthLocator(bymonth=[1, 7]))
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b %Y"))
    ax.set_title("$10,000 USD account, Dec 2023 – Nov 2026 (hourly data)", color=INK)
    ax.legend(loc="upper left", fontsize=8.5)
    for a in axes:
        a.grid(axis="x", visible=False)
    fig.tight_layout()
    fig.savefig(FIGS / "fig8_strategy_equity.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    main()
