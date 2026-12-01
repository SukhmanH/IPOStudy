"""
Backtest of the "HAR volatility + Student-t valuation" strategy on Polymarket
BTC 15-minute Up/Down markets.

Model (as described in the post):
  1. HAR:  ln v_tau = b0 + b1 ln RV1 + b5 ln RV5 + b15 ln RV15   (fit separately per tau)
           RV1/RV5/RV15 = sum of squared 1-min log returns over the last 1/5/15 minutes,
           v_tau = realized variance over the remaining tau minutes.
  2. Student-t: p_up = 1 - T_nu((ln(K/S) - mu) / s),  s^2 = v_tau (nu-2)/nu,  mu = 0.
  Enter when p_model - ask - fee >= threshold; hold to settlement; one entry per market.

Two market regimes exist in the data:
  "end"  : Up iff BTC price at end of window >= price at start (through ~Aug 2026)
  "twap" : Up iff Chainlink TWAP over the window >= price at start (from ~Sep 2026)
For the twap regime we test both the model exactly as posted (terminal-price digital) and a
TWAP-adjusted version (effective strike from the already-elapsed part of the average and the
variance of an average of the remaining path).

Execution: Polymarket 1-min price history (book midpoint). Buy at mid + HALF_SPREAD,
taker fee 0.07 * p * (1-p) per share (verified against fees actually charged on 15m/5m
crypto markets). Default fill = first quote at least LAT seconds after the decision time
(no look-ahead). An "optimistic" fill using the last quote at/just before the decision
is reported as a stale-quote upper bound.
"""
import json, sys
import numpy as np, pandas as pd
from scipy import stats, optimize

D = "data"; R = "results"
HALF_SPREAD = 0.005
FEE_C = 0.07
LAT = 5
TRAIN_END = pd.Timestamp("2026-07-15", tz="UTC").value // 10**9
THRESHOLDS = [0.0, 0.02, 0.03, 0.05, 0.08]

# ---------------- BTC minute data ----------------
btc = pd.read_csv(f"{D}/btc_1m.csv")
t0 = int(btc.ts.min()); n = int((btc.ts.max() - t0) // 60) + 1
close = np.full(n, np.nan); close[((btc.ts - t0) // 60).astype(int)] = btc.close
close = pd.Series(close).ffill().values                    # fill rare gaps
# S(T) = price at minute boundary T = close of candle starting at T-60
def idx(T): return ((np.asarray(T) - 60 - t0) // 60).astype(int)
lc = np.log(close)
r = np.r_[np.nan, np.diff(lc)]                              # r[i] = return of candle i
r2 = r ** 2
cs = np.r_[0, np.nancumsum(r2)]                             # cs[i] = sum r2[0:i]
def rv_back(i, k): return cs[i + 1] - cs[i + 1 - k]          # last k candles ending at candle i
def rv_fwd(i, k): return cs[i + 1 + k] - cs[i + 1]           # next k candles after candle i
EPS = 1e-12

def features(i):
    return np.column_stack([np.ones(len(i)), np.log(rv_back(i, 1) + EPS),
                            np.log(rv_back(i, 5) + EPS), np.log(rv_back(i, 15) + EPS)])

# ---------------- fit HAR per tau and Student-t nu on training period ----------------
train_T = np.arange(t0 + 60 * 20, TRAIN_END, 60)
ti = idx(train_T)
har = {}
for tau in range(1, 15):
    X = features(ti); y = np.log(rv_fwd(ti, tau) + EPS)
    ok = np.isfinite(y) & np.isfinite(X).all(1) & (rv_fwd(ti, tau) > 0)
    b, *_ = np.linalg.lstsq(X[ok], y[ok], rcond=None)
    res = y[ok] - X[ok] @ b
    smear = np.mean(np.exp(res))                            # Duan smearing: E[v] not exp(E[ln v])
    har[tau] = (b, smear, 1 - res.var() / y[ok].var())
def v_hat(i, tau):
    b, smear, _ = har[tau]; return np.exp(features(i) @ b) * smear

# standardized terminal returns -> nu by MLE (unit-variance t)
z = []
for tau in range(1, 15):
    i = ti[:: 7]
    ret = lc[i + tau] - lc[i]
    z.append(ret / np.sqrt(v_hat(i, tau)))
z = np.concatenate(z); z = z[np.isfinite(z)]
def nll(nu): s = np.sqrt((nu - 2) / nu); return -stats.t.logpdf(z / s, nu).sum() + len(z) * np.log(s)
NU = optimize.minimize_scalar(nll, bounds=(2.05, 60), method="bounded").x
print(f"Student-t nu = {NU:.2f}; std of standardized returns = {z.std():.3f}")
for tau in (1, 5, 10, 14):
    b, sm, r2_ = har[tau]
    print(f"  HAR tau={tau:2d}: b0={b[0]:.2f} b1={b[1]:.3f} b5={b[2]:.3f} b15={b[3]:.3f}  R2(log)={r2_:.3f}")

def p_end(S, K, v):
    s = np.sqrt(v * (NU - 2) / NU)
    return 1 - stats.t.cdf(np.log(K / S) / s, NU)

def p_twap(S, K, v, tau, known_sum, n_tot=15):
    """Up iff sum of all n_tot minute prices >= n_tot*K. known_sum = sum of elapsed ones."""
    need = n_tot * K - known_sum
    out = np.ones_like(S)
    pos = need > 0
    var_avg = v * (tau + 1) * (2 * tau + 1) / (6 * tau ** 2)
    s = np.sqrt(var_avg * (NU - 2) / NU)
    out[pos] = 1 - stats.t.cdf(np.log(need[pos] / (tau[pos] * S[pos])) / s[pos], NU)
    return out

# ---------------- Polymarket markets -> decision rows ----------------
rows = []
for line in open(f"{D}/pm_btc15m.jsonl"):
    m = json.loads(line)
    if m["up_won"] not in ("0", "1") or len(m["hist"]) < 5: continue
    W = m["ts"]; ht = np.array([h["t"] for h in m["hist"]]); hp = np.array([h["p"] for h in m["hist"]])
    K = close[idx(W)]
    prices = close[idx(W + 60 * np.arange(1, 16))]
    proxy_end = int(prices[-1] >= K); proxy_twap = int(prices.mean() >= K)
    for e in range(1, 15):
        T = W + 60 * e
        a = np.searchsorted(ht, T + LAT)                        # first quote >= T+LAT
        mid = hp[a] if a < len(ht) and ht[a] < T + LAT + 60 else np.nan
        b = np.searchsorted(ht, T + LAT, side="right") - 1      # last quote <= T+LAT (stale-quote bound)
        mid_stale = hp[b] if b >= 0 and ht[b] > T - 60 else np.nan
        rows.append((W, e, 15 - e, m["rule"], int(m["up_won"]), K, close[idx(T)],
                     prices[:e].sum(), mid, mid_stale, proxy_end, proxy_twap, m["volume"] or 0))
df = pd.DataFrame(rows, columns=["W", "e", "tau", "rule", "up", "K", "S", "known_sum", "mid", "mid_stale",
                                 "proxy_end", "proxy_twap", "volume"])
ii = idx(df.W + 60 * df.e)
df["v"] = np.nan
for tau in range(1, 15):
    s = df.tau == tau; df.loc[s, "v"] = v_hat(ii[s.values], tau)
df["p_posted"] = p_end(df.S.values, df.K.values, df.v.values)
df["p_twapadj"] = p_twap(df.S.values, df.K.values, df.v.values, df.tau.values.astype(float), df.known_sum.values)
df["p_model"] = np.where(df.rule == "twap", df.p_twapadj, df.p_posted)
df["oos"] = df.W >= TRAIN_END

# ---------------- reporting ----------------
out = []
def say(s=""): print(s); out.append(s)
first = df[df.e == 1]
say(f"\nMarkets: {first.groupby('rule').size().to_dict()}  "
    f"(end-rule {pd.to_datetime(first[first.rule=='end'].W.min(),unit='s').date()}..{pd.to_datetime(first[first.rule=='end'].W.max(),unit='s').date()}, "
    f"twap-rule {pd.to_datetime(first[first.rule=='twap'].W.min(),unit='s').date()}..{pd.to_datetime(first[first.rule=='twap'].W.max(),unit='s').date()})")
say("Coinbase proxy vs actual Polymarket resolution: "
    f"end-rule {np.mean(first[first.rule=='end'].proxy_end == first[first.rule=='end'].up):.3f}, "
    f"twap-rule (TWAP proxy) {np.mean(first[first.rule=='twap'].proxy_twap == first[first.rule=='twap'].up):.3f}, "
    f"twap-rule (end-price proxy) {np.mean(first[first.rule=='twap'].proxy_end == first[first.rule=='twap'].up):.3f}")

def brier(p, y): return np.mean((p - y) ** 2)
def ll(p, y): p = np.clip(p, 1e-4, 1 - 1e-4); return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))
say("\nForecast accuracy at decision time (out-of-sample, rows with a market quote):")
say(f"{'regime':6s} {'forecast':22s} {'Brier':>7s} {'LogLoss':>8s}   n")
cal = []
for rule in ["end", "twap"]:
    d = df[(df.rule == rule) & df.oos & df.mid.notna()]
    cands = [("market mid (after T)", d.mid), ("model as posted", d.p_posted)]
    if rule == "twap": cands.append(("model TWAP-adjusted", d.p_twapadj))
    for name, p in cands:
        say(f"{rule:6s} {name:22s} {brier(p, d.up):7.4f} {ll(p, d.up):8.4f}   {len(d)}")
        cal.append((rule, name, brier(p, d.up), ll(p, d.up), len(d)))

def trade(d, pcol, mcol, thr):
    """One entry per market: first minute where modeled edge >= thr on Up or Down."""
    p = d[pcol].values; m = d[mcol].values
    ask_u = m + HALF_SPREAD; ask_d = 1 - m + HALF_SPREAD
    fee_u = FEE_C * ask_u * (1 - ask_u); fee_d = FEE_C * ask_d * (1 - ask_d)
    eu = p - ask_u - fee_u; ed = (1 - p) - ask_d - fee_d
    ok = np.isfinite(m) & (ask_u < 1) & (ask_d < 1)
    sig = ok & ((eu >= thr) | (ed >= thr))
    t = d.loc[sig].assign(side=np.where(eu[sig] >= ed[sig], "up", "down"),
                         cost=np.where(eu[sig] >= ed[sig], ask_u[sig] + fee_u[sig], ask_d[sig] + fee_d[sig]),
                         edge=np.maximum(eu[sig], ed[sig]))
    t = t.sort_values(["W", "e"]).groupby("W").head(1)
    t["win"] = np.where(t.side == "up", t.up, 1 - t.up)
    t["pnl"] = t.win - t.cost
    return t

say("\nTrading results: $1-payout contracts, one entry per market, held to settlement")
say("pnl/ct = average profit per contract in cents (after half-spread + fee). t = t-stat of mean.")
hdr = f"{'regime':5s} {'sample':4s} {'model':12s} {'fill':6s} {'thr':>4s} {'trades':>6s} {'win%':>5s} {'avg cost':>8s} {'edge':>5s} {'pnl/ct':>7s} {'t':>6s} {'ROI%':>6s}"
say(hdr)
res = []
for rule in ["end", "twap"]:
    for samp, sel in [("IS", ~df.oos), ("OOS", df.oos)]:
        if rule == "twap" and samp == "IS": continue
        d = df[(df.rule == rule) & sel]
        models = [("posted", "p_posted")] + ([("twap-adj", "p_twapadj")] if rule == "twap" else [])
        for mname, pcol in models:
            for fill, mcol in [("next", "mid"), ("stale", "mid_stale")]:
                for thr in THRESHOLDS:
                    t = trade(d, pcol, mcol, thr)
                    if len(t) == 0: continue
                    mu, sd = t.pnl.mean(), t.pnl.std(ddof=1)
                    tt = mu / sd * np.sqrt(len(t)) if sd > 0 else np.nan
                    row = (rule, samp, mname, fill, thr, len(t), 100 * t.win.mean(), t.cost.mean(),
                           100 * t.edge.mean(), 100 * mu, tt, 100 * t.pnl.sum() / t.cost.sum())
                    res.append(row)
                    say(f"{rule:5s} {samp:4s} {mname:12s} {fill:6s} {thr:4.2f} {len(t):6d} {row[6]:5.1f} {row[7]:8.3f} "
                        f"{row[8]:5.1f} {row[9]:7.2f} {tt:6.2f} {row[11]:6.2f}")
pd.DataFrame(res, columns=["rule", "sample", "model", "fill", "threshold", "trades", "win_pct", "avg_cost",
                           "avg_model_edge_c", "pnl_per_contract_c", "t_stat", "roi_pct"]).to_csv(f"{R}/trading_results.csv", index=False)
pd.DataFrame(cal, columns=["rule", "forecast", "brier", "logloss", "n"]).to_csv(f"{R}/forecast_accuracy.csv", index=False)

# calibration of modeled edge: does a 5c modeled edge realize 5c?
say("\nRealized vs modeled edge (OOS, next-quote fill, threshold 0, by modeled-edge bucket):")
for rule, pcol in [("end", "p_posted"), ("twap", "p_posted"), ("twap", "p_twapadj")]:
    # all decision minutes (not first-only) for the bucket table
    d = df[(df.rule == rule) & df.oos & df.mid.notna()].copy()
    m = d.mid.values; p = d[pcol].values
    au = m + HALF_SPREAD; ad = 1 - m + HALF_SPREAD
    eu = p - au - FEE_C * au * (1 - au); ed = (1 - p) - ad - FEE_C * ad * (1 - ad)
    up_side = eu >= ed
    edge = np.where(up_side, eu, ed)
    pnl = np.where(up_side, d.up - au - FEE_C * au * (1 - au), (1 - d.up) - ad - FEE_C * ad * (1 - ad))
    b = pd.cut(edge, [-1, 0, 0.02, 0.05, 0.1, 0.2, 1])
    g = pd.DataFrame({"b": b, "edge": edge, "pnl": pnl}).groupby("b", observed=True).agg(n=("pnl", "size"), modeled=("edge", "mean"), realized=("pnl", "mean"))
    say(f"  {rule} / {pcol}:")
    for k, v in g.iterrows():
        say(f"    edge {str(k):14s} n={int(v.n):6d}  modeled {100*v.modeled:6.2f}c  realized {100*v.realized:6.2f}c")
open(f"{R}/summary.txt", "w").write("\n".join(out))
df.to_csv(f"{D}/decisions.csv.gz", index=False)
