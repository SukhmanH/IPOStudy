"""
adr_backtest.py -- mechanical test of "Axum ADR V7 - Auction Delta Reversal" (see
../PREREGISTRATION.md) on Binance USD-M perpetual 1-minute bars with real taker delta.

Run: python3 adr_test/src/adr_backtest.py
Out: adr_test/results/*.csv, adr_test/results/summary.json, adr_test/figs/adr_*.png
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

ROOT = Path(__file__).resolve().parents[1]
CACHE, RES, FIGS = ROOT / "data" / "cache", ROOT / "results", ROOT / "figs"
RES.mkdir(exist_ok=True)
FIGS.mkdir(exist_ok=True)
TAKER, MAKER, SLIP = 0.0005, 0.0002, 0.0001
HALF2 = pd.Timestamp("2024-01-01", tz="UTC")
N_BOOT, SEED = 10_000, 42
VARIANTS = {  # name: (band k, target multiple of SD from VWAP, use delta conditions)
    "V0_2SD_delta_target1SD": (2.0, 1.0, True),
    "V0_2SD_delta_targetVWAP": (2.0, 0.0, True),
    "V1_2SD_no_delta_target1SD": (2.0, 1.0, False),
    "V2_1SD_delta_targetVWAP": (1.0, 0.0, True),
}


# ----------------------------------------------------------------------------- indicator
def prepare(sym: str) -> pd.DataFrame:
    df = pd.read_parquet(CACHE / f"{sym}_1m.parquet")
    df = df.sort_values("ts").reset_index(drop=True)
    p = (df["high"] + df["low"] + df["close"]) / 3
    day = df["ts"].dt.floor("D")
    g = df.groupby(day, sort=False)
    cv = g["volume"].cumsum()
    cvp = (df["volume"] * p).groupby(day, sort=False).cumsum()
    cvp2 = (df["volume"] * p * p).groupby(day, sort=False).cumsum()
    vwap = (cvp / cv).where(cv > 0, p)
    var = (cvp2 / cv - vwap * vwap).where(cv > 0, 0.0)
    df["vwap"] = vwap
    df["sd"] = np.sqrt(var.clip(lower=0))
    df["delta"] = 2 * df["taker_buy_volume"] - df["volume"]
    df["avg20"] = df["volume"].shift(1).rolling(20, min_periods=20).mean().fillna(np.inf)
    local = df["ts"].dt.tz_convert("America/Los_Angeles")
    mins = local.dt.hour * 60 + local.dt.minute
    df["inwin"] = mins < 16 * 60                       # 12:00 AM - 3:59 PM Pacific
    df["winlast"] = mins == 16 * 60 - 1                # 3:59 PM Pacific bar: time exit
    df["day_id"] = (day - pd.Timestamp("1970-01-01", tz="UTC")).dt.days.astype(np.int64)
    return df


@njit(cache=True)
def simulate(o, h, l, c, v, delta, avg20, vwap, sd, day, inwin, winlast, k, tgt, use_delta, slip, stop_first=True):
    n = len(c)
    cap = n // 5 + 10
    e_i = np.empty(cap, np.int64); x_i = np.empty(cap, np.int64); side = np.empty(cap, np.int64)
    e_px = np.empty(cap); x_px = np.empty(cap); st_px = np.empty(cap); why = np.empty(cap, np.int64)
    nt = 0
    pos = 0
    ent = 0.0
    stop = 0.0
    ent_i = 0
    up_in = False; up_hi = 0.0; up_div = False
    dn_in = False; dn_lo = 0.0; dn_div = False
    for i in range(1, n):
        new_day = day[i] != day[i - 1]
        if new_day:
            up_in = False; up_div = False; dn_in = False; dn_div = False
        # ---------------- manage an open position on this bar
        if pos != 0 and i > ent_i:
            px = -1.0
            r = -1
            if pos == -1:
                tg = vwap[i] + tgt * sd[i]
                if (not stop_first) and l[i] <= tg and o[i] < stop:
                    px = min(o[i], tg); r = 0
                elif h[i] >= stop:
                    px = max(o[i], stop) * (1 + slip); r = 1
                elif l[i] <= tg:
                    px = min(o[i], tg); r = 0
                elif winlast[i] or new_day:
                    px = c[i]; r = 2
            else:
                tg = vwap[i] - tgt * sd[i]
                if (not stop_first) and h[i] >= tg and o[i] > stop:
                    px = max(o[i], tg); r = 0
                elif l[i] <= stop:
                    px = min(o[i], stop) * (1 - slip); r = 1
                elif h[i] >= tg:
                    px = max(o[i], tg); r = 0
                elif winlast[i] or new_day:
                    px = c[i]; r = 2
            if r >= 0:
                e_i[nt] = ent_i; x_i[nt] = i; side[nt] = pos; e_px[nt] = ent; x_px[nt] = px
                st_px[nt] = stop; why[nt] = r
                nt += 1
                pos = 0
        if sd[i] <= 0:
            continue
        U = vwap[i] + k * sd[i]
        L = vwap[i] - k * sd[i]
        Uprev = vwap[i - 1] + k * sd[i - 1]
        Lprev = vwap[i - 1] - k * sd[i - 1]
        # ---------------- upper excursion (short side)
        div_before = up_div
        if not up_in:
            if h[i] > U:
                up_in = True; up_hi = h[i]; up_div = delta[i] <= 0
                div_before = False
        else:
            if h[i] > up_hi:
                up_hi = h[i]
                if delta[i] <= 0:
                    up_div = True
        if up_in and pos == 0 and inwin[i] and not winlast[i]:
            rej = c[i] < U and (h[i] >= U or c[i - 1] >= Uprev)
            ok = rej
            if use_delta:
                ok = ok and div_before and delta[i] < 0 and v[i] >= avg20[i]
            tg = vwap[i] + tgt * sd[i]
            if ok and c[i] > tg and up_hi > c[i]:
                pos = -1; ent = c[i]; stop = up_hi; ent_i = i
                up_in = False; up_div = False
        if up_in and l[i] <= vwap[i]:
            up_in = False; up_div = False
        # ---------------- lower excursion (long side)
        div_before = dn_div
        if not dn_in:
            if l[i] < L:
                dn_in = True; dn_lo = l[i]; dn_div = delta[i] >= 0
                div_before = False
        else:
            if l[i] < dn_lo:
                dn_lo = l[i]
                if delta[i] >= 0:
                    dn_div = True
        if dn_in and pos == 0 and inwin[i] and not winlast[i]:
            rec = c[i] > L and (l[i] <= L or c[i - 1] <= Lprev)
            ok = rec
            if use_delta:
                ok = ok and div_before and delta[i] > 0 and v[i] >= avg20[i]
            tg = vwap[i] - tgt * sd[i]
            if ok and c[i] < tg and dn_lo < c[i]:
                pos = 1; ent = c[i]; stop = dn_lo; ent_i = i
                dn_in = False; dn_div = False
        if dn_in and h[i] >= vwap[i]:
            dn_in = False; dn_div = False
    return e_i[:nt], x_i[:nt], side[:nt], e_px[:nt], x_px[:nt], st_px[:nt], why[:nt]


def run_variant(df: pd.DataFrame, k: float, tgt: float, use_delta: bool, stop_first: bool = True) -> pd.DataFrame:
    a = lambda col: df[col].to_numpy(np.float64)  # noqa: E731
    e_i, x_i, side, e_px, x_px, st_px, why = simulate(
        a("open"), a("high"), a("low"), a("close"), a("volume"), a("delta"), a("avg20"), a("vwap"), a("sd"),
        df["day_id"].to_numpy(np.int64), df["inwin"].to_numpy(np.bool_), df["winlast"].to_numpy(np.bool_),
        k, tgt, use_delta, SLIP, stop_first)
    t = pd.DataFrame({"entry_ts": df["ts"].to_numpy()[e_i], "exit_ts": df["ts"].to_numpy()[x_i],
                      "side": np.where(side == 1, "long", "short"), "entry": e_px, "exit": x_px, "stop": st_px,
                      "reason": pd.Categorical.from_codes(why, ["target", "stop", "time"])})
    sgn = np.where(side == 1, 1.0, -1.0)
    t["gross"] = sgn * (t["exit"] / t["entry"] - 1)
    t["fees"] = TAKER + np.where(t["reason"] == "target", MAKER, TAKER)
    t["net"] = t["gross"] - t["fees"]
    t["risk"] = (t["entry"] - t["stop"]).abs() / t["entry"]
    t["R"] = t["gross"] / t["risk"]
    t["minutes"] = (t["exit_ts"] - t["entry_ts"]).dt.total_seconds() / 60
    return t


# ----------------------------------------------------------------------------- stats
def day_boot_ci(t: pd.DataFrame, col: str = "net") -> tuple[float, float]:
    if len(t) < 10:
        return np.nan, np.nan
    rng = np.random.default_rng(SEED)
    g = t.groupby(t["entry_ts"].dt.floor("D"))[col].agg(["sum", "count"])
    s, n = g["sum"].to_numpy(), g["count"].to_numpy()
    idx = rng.integers(0, len(g), size=(N_BOOT, len(g)))
    means = s[idx].sum(axis=1) / n[idx].sum(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def describe(t: pd.DataFrame, days: int) -> dict:
    if len(t) == 0:
        return {"trades": 0}
    w, ls = t.loc[t["net"] > 0, "net"], t.loc[t["net"] <= 0, "net"]
    lo, hi = day_boot_ci(t)
    avg_w, avg_l = (w.mean() if len(w) else 0.0), (-ls.mean() if len(ls) else 0.0)
    return {"trades": len(t), "trades_per_day": len(t) / days, "win_rate": (t["net"] > 0).mean(),
            "breakeven_win_rate": avg_l / (avg_w + avg_l) if (avg_w + avg_l) > 0 else np.nan,
            "mean_gross": t["gross"].mean(), "mean_net": t["net"].mean(), "median_net": t["net"].median(),
            "ci_lo": lo, "ci_hi": hi, "avg_R_gross": t["R"].mean(), "median_risk": t["risk"].median(),
            "target_share": (t["reason"] == "target").mean(), "stop_share": (t["reason"] == "stop").mean(),
            "time_share": (t["reason"] == "time").mean(),
            "profit_factor": w.sum() / -ls.sum() if ls.sum() < 0 else np.nan,
            "compounded_net": float(np.prod(1 + t["net"].to_numpy()) - 1),
            "median_minutes": t["minutes"].median()}


def main() -> None:
    rows, years, trades_all, curves = [], [], [], {}
    for sym in ["BTCUSDT", "ETHUSDT"]:
        df = prepare(sym)
        ndays_all = df["day_id"].nunique()
        h2 = df["ts"] >= HALF2
        nd1, nd2 = df.loc[~h2, "day_id"].nunique(), df.loc[h2, "day_id"].nunique()
        for name, (k, tgt, use_delta) in VARIANTS.items():
            t = run_variant(df, k, tgt, use_delta)
            t.insert(0, "variant", name)
            t.insert(0, "symbol", sym)
            trades_all.append(t)
            for part, sub, nd in [("all", t, ndays_all), ("2021-2023", t[t["entry_ts"] < HALF2], nd1),
                                  ("2024-2026", t[t["entry_ts"] >= HALF2], nd2)]:
                rows.append({"symbol": sym, "variant": name, "period": part, "side": "both", **describe(sub, nd)})
                for sd_ in ["long", "short"]:
                    rows.append({"symbol": sym, "variant": name, "period": part, "side": sd_,
                                 **describe(sub[sub["side"] == sd_], nd)})
            for y, sub in t.groupby(t["entry_ts"].dt.year):
                years.append({"symbol": sym, "variant": name, "year": y, "trades": len(sub),
                              "win_rate": (sub["net"] > 0).mean(), "mean_net": sub["net"].mean(),
                              "compounded_net": float(np.prod(1 + sub["net"].to_numpy()) - 1)})
            eq = (1 + t.set_index("exit_ts")["net"]).cumprod()
            curves[(sym, name)] = eq
        print(sym, "done", flush=True)
    S = pd.DataFrame(rows)
    S.to_csv(RES / "adr_summary.csv", index=False)
    # Robustness (added after the first results): the most generous fill assumption.  When a bar
    # touches both stop and target, assume the TARGET was hit first.
    rob = []
    for sym in ["BTCUSDT", "ETHUSDT"]:
        df = prepare(sym)
        nd = df["day_id"].nunique()
        for name in ["V0_2SD_delta_target1SD", "V0_2SD_delta_targetVWAP"]:
            k, tgt, use_delta = VARIANTS[name]
            base = run_variant(df, k, tgt, use_delta, True)
            opt = run_variant(df, k, tgt, use_delta, False)
            rob.append({"symbol": sym, "variant": name, "fill_assumption": "target first (generous)", **describe(opt, nd),
                        "share_trades_exit_changed": float((base["exit"].values[:min(len(base), len(opt))] !=
                                                            opt["exit"].values[:min(len(base), len(opt))]).mean())})
    R = pd.DataFrame(rob)
    R.to_csv(RES / "adr_robustness_generous_fills.csv", index=False)
    print(R[["symbol", "variant", "trades", "win_rate", "mean_gross", "mean_net", "ci_lo", "ci_hi",
             "share_trades_exit_changed"]].round(5).to_string(index=False))
    pd.DataFrame(years).to_csv(RES / "adr_per_year.csv", index=False)
    T = pd.concat(trades_all, ignore_index=True)
    T.to_parquet(RES / "adr_trades.parquet", index=False)
    v0 = S[(S["symbol"] == "BTCUSDT") & (S["variant"] == "V0_2SD_delta_target1SD") & (S["side"] == "both")]
    h1r = v0[v0["period"] == "2021-2023"].iloc[0]
    h2r = v0[v0["period"] == "2024-2026"].iloc[0]
    works = bool(h1r["mean_net"] > 0 and h1r["ci_lo"] > 0 and h2r["mean_net"] > 0 and h2r["ci_lo"] > 0)
    summ = {"verdict_V0_BTC": "WORKS" if works else "DOES NOT WORK",
            "V0_BTC_2021_2023": {k_: h1r[k_] for k_ in ["trades", "win_rate", "mean_net", "ci_lo", "ci_hi"]},
            "V0_BTC_2024_2026": {k_: h2r[k_] for k_ in ["trades", "win_rate", "mean_net", "ci_lo", "ci_hi"]}}
    (RES / "summary.json").write_text(json.dumps(summ, indent=2, default=float))
    pd.set_option("display.width", 250)
    cols = ["symbol", "variant", "period", "side", "trades", "trades_per_day", "win_rate", "breakeven_win_rate",
            "mean_gross", "mean_net", "ci_lo", "ci_hi", "avg_R_gross", "median_risk", "target_share", "stop_share",
            "time_share", "profit_factor", "compounded_net", "median_minutes"]
    print(S[S["side"] == "both"][cols].round(5).to_string(index=False))
    print(json.dumps(summ, indent=1, default=float))
    make_fig(curves)


def make_fig(curves: dict | None = None) -> None:
    """Cumulative P&L from a fixed $1,000 position per trade, author's setup, before and after fees."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    SURF, INK, INK2, MUTED, GRID, BASE_ = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
    plt.rcParams.update({"figure.facecolor": SURF, "axes.facecolor": SURF, "savefig.facecolor": SURF,
                         "axes.edgecolor": BASE_, "xtick.color": MUTED, "ytick.color": MUTED, "axes.labelcolor": INK2,
                         "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.spines.left": False, "legend.frameon": False,
                         "axes.titlelocation": "left", "axes.titlesize": 10.5, "font.size": 9.5})
    def money(x: float) -> str:
        return f"−${abs(x):,.0f}" if x < 0 else f"${x:,.0f}"
    T = pd.read_parquet(RES / "adr_trades.parquet")
    T = T[T["variant"] == "V0_2SD_delta_target1SD"]
    fig, ax = plt.subplots(figsize=(11, 4.8))
    for sym, col in [("BTCUSDT", "#2a78d6"), ("ETHUSDT", "#eb6834")]:
        t = T[T["symbol"] == sym].sort_values("exit_ts")
        for kind, lw, alpha, lab in [("net", 2.2, 1.0, "after fees"), ("gross", 1.4, 0.55, "before fees")]:
            cum = (1000 * t[kind]).cumsum()
            ax.plot(t["exit_ts"], cum.values, color=col, lw=lw, alpha=alpha, label=f"{sym[:3]} {lab}")
            ax.annotate(money(cum.iloc[-1]), (t["exit_ts"].iloc[-1], cum.iloc[-1]), xytext=(6, 0),
                        textcoords="offset points", va="center", fontsize=8.5, color=INK2)
    ax.axhline(0, color=BASE_, lw=1)
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v_, _: money(v_)))
    ax.set_ylabel("Cumulative P&L, $1,000 position per trade")
    ax.set_title("Author's setup (±2 SD + delta divergence, target ±1 SD), 2021–2026", color=INK)
    ax.legend(loc="lower left", fontsize=8.5, ncol=2)
    ax.grid(axis="x", visible=False)
    fig.tight_layout()
    fig.savefig(FIGS / "adr_equity.png", dpi=160)
    plt.close(fig)


if __name__ == "__main__":
    main()
