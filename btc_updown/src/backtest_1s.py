"""
Time-synchronized backtest of the HAR + Student-t strategy on Polymarket BTC 15-minute Up/Down.

Uses Binance BTCUSDT 1-second closes so the model's BTC price can be taken at the same instant
as each Polymarket quote (prices-history snapshot, ~1/minute). For a quote stamped q:
    S      = BTC price at q - LAG seconds   (the model knows only what was known just before q)
    K      = BTC price at the window start (same feed, so exchange basis cancels in ln(K/S))
    RV1/5/15 from 1-minute returns sampled backwards from q - LAG
    tau    = seconds remaining / 60
Buy at quote mid + HALF_SPREAD, taker fee 0.07 * p * (1-p) per share; hold to settlement;
one entry per market (first quote where modeled edge >= threshold).

Models:
  posted   : exactly the post -- terminal-price digital, p = 1 - T_nu(ln(K/S)/s_tau)
  twap-adj : for TWAP-settled markets (from Aug 7 2026). Despite the wording, outcomes match
             "60s TWAP over the final minute >= 60s TWAP over the minute before the start" 98.4%
             of the time (vs 82.7% for a full-window average), so that rule is modeled.
HAR coefficients (per integer tau) and nu are fit on Jun 1 - Jul 15 2026 only; everything after
is out-of-sample.

Usage: python src/backtest_1s.py [LAG_SECONDS]
"""
import json, sys
import numpy as np, pandas as pd
from scipy import stats, optimize

LAG = int(sys.argv[1]) if len(sys.argv) > 1 else 2
D, R = "data", "results"
HALF_SPREAD, FEE_C = 0.005, 0.07
START = 1780185600
TRAIN_END = int(pd.Timestamp("2026-07-15", tz="UTC").timestamp())
THRESHOLDS = [0.0, 0.02, 0.03, 0.05, 0.08, 0.12]
EPS = 1e-12

px = np.load(f"{D}/btc_1s.npy")
px = pd.Series(px).ffill().values
lpx = np.log(px)
def P(ts): return px[np.asarray(ts, dtype=np.int64) - START]
def LP(ts): return lpx[np.asarray(ts, dtype=np.int64) - START]

def rv_back(T, k):          # sum of k squared 1-min returns ending at T
    return sum((LP(T - 60 * j) - LP(T - 60 * (j + 1))) ** 2 for j in range(k))
def feats(T):
    return np.column_stack([np.ones(len(T)), np.log(rv_back(T, 1) + EPS),
                            np.log(rv_back(T, 5) + EPS), np.log(rv_back(T, 15) + EPS)])

# ---------- fit HAR (per tau) + nu on training period, 1-min grid ----------
Ttr = np.arange(START + 3600, TRAIN_END - 3600, 60)
Xtr = feats(Ttr); har = {}
for tau in range(1, 16):
    fwd = rv_back(Ttr + 60 * tau, tau)
    y = np.log(fwd + EPS); ok = (fwd > 0) & np.isfinite(Xtr).all(1)
    b, *_ = np.linalg.lstsq(Xtr[ok], y[ok], rcond=None)
    res = y[ok] - Xtr[ok] @ b
    har[tau] = (b, np.mean(np.exp(res)), 1 - res.var() / y[ok].var())
def v_hat(T, tau_min):
    """variance over remaining tau_min (fractional) minutes: HAR at ceil(tau), scaled linearly."""
    tc = np.clip(np.ceil(tau_min).astype(int), 1, 15); out = np.empty(len(T)); X = feats(T)
    for k in np.unique(tc):
        s = tc == k; b, sm, _ = har[k]
        out[s] = np.exp(X[s] @ b) * sm * (tau_min[s] / k)
    return out
z = []
for tau in range(1, 16):
    T = Ttr[::5]; z.append((LP(T + 60 * tau) - LP(T)) / np.sqrt(v_hat(T, np.full(len(T), float(tau)))))
z = np.concatenate(z); z = z[np.isfinite(z)]
def nll(nu): s = np.sqrt((nu - 2) / nu); return -stats.t.logpdf(z / s, nu).sum() + len(z) * np.log(s)
NU = optimize.minimize_scalar(nll, bounds=(2.05, 60), method="bounded").x

out = []
def say(s=""): print(s); out.append(s)
say(f"LAG = {LAG}s.  Student-t nu = {NU:.2f} (std of standardized returns {z.std():.3f})")
for tau in (1, 5, 10, 15):
    b, sm, r2 = har[tau]
    say(f"  HAR tau={tau:2d}: b0={b[0]:+.2f} b1={b[1]:.3f} b5={b[2]:.3f} b15={b[3]:.3f}  R2(log)={r2:.3f}")

# ---------- build decision rows at every quote ----------
rows = []; proxy = []
for line in open(f"{D}/pm_all.jsonl"):
    m = json.loads(line)
    if m["up_won"] not in ("0", "1"): continue
    W = m["ts"]; up = int(m["up_won"])
    if W + 901 >= START + len(px): continue
    K = P(W); K60 = px[W - 60 - START: W - START].mean()          # spot and 60s-TWAP reference
    proxy.append((m["rule"], up, int(P(W + 900) >= K),
                  int(px[W + 840 - START: W + 900 - START].mean() >= K60)))
    for h in m["hist"]:
        q = h["t"]
        if not (W + 30 <= q <= W + 890): continue
        t = q - LAG
        a = W + 840                                                 # start of final 60s TWAP
        ks = px[a - START: t - START + 1].sum() if t >= a else 0.0
        kn = t - a + 1 if t >= a else 0
        rows.append((W, q, m["rule"], up, h["p"], K, K60, (W + 900 - q) / 60, ks, kn))
df = pd.DataFrame(rows, columns=["W", "q", "rule", "up", "mid", "K", "K60", "tau", "known_sum", "n_known"])
pr = pd.DataFrame(proxy, columns=["rule", "up", "end", "twap"])
Tq = (df.q - LAG).values
df["S"] = P(Tq)
df["v"] = v_hat(Tq, df.tau.values)
s = np.sqrt(df.v * (NU - 2) / NU)
df["p_posted"] = 1 - stats.t.cdf(np.log(df.K / df.S) / s, NU)
# TWAP rule (verified against outcomes): Up iff mean(BTC over last 60s of window) >= mean(BTC over 60s before start).
# Before the last minute: variance = v * (tau - 1 + 1/3) / tau.  Inside it: effective strike from the elapsed part,
# variance of the remaining average = v / 3.
tau_eff = (df.q - LAG - (df.W + 900)).abs() / 60.0                  # remaining minutes from the info time
in_last = df.n_known > 0
v_pre = df.v * np.clip(tau_eff - 2 / 3, 1 / 3, None) / np.clip(tau_eff, 1e-6, None)
s_pre = np.sqrt(v_pre * (NU - 2) / NU)
p_pre = 1 - stats.t.cdf(np.log(df.K60 / df.S) / s_pre, NU)
need = 60 * df.K60 - df.known_sum; n_rem = (60 - df.n_known).clip(lower=1)
s_in = np.sqrt(df.v / 3 * (NU - 2) / NU)
p_in = np.where(need <= 0, 1.0, 1 - stats.t.cdf(np.log(np.clip(need, 1e-9, None) / (n_rem * df.S)) / s_in, NU))
df["p_twapadj"] = np.where(in_last, p_in, p_pre)
# Baseline without HAR or fat tails: constant per-minute variance (training median), normal cdf, correct rule.
V1 = np.nanmedian(rv_back(Ttr, 1))
vc = V1 * df.tau
pre_c = 1 - stats.norm.cdf(np.log(df.K60 / df.S) / np.sqrt(vc * np.clip(tau_eff - 2 / 3, 1 / 3, None) / np.clip(tau_eff, 1e-6, None)))
in_c = np.where(need <= 0, 1.0, 1 - stats.norm.cdf(np.log(np.clip(need, 1e-9, None) / (n_rem * df.S)) / np.sqrt(vc / 3)))
end_c = 1 - stats.norm.cdf(np.log(df.K / df.S) / np.sqrt(vc))
df["p_naive"] = np.where(df.rule == "twap", np.where(in_last, in_c, pre_c), end_c)
df["oos"] = df.W >= TRAIN_END
df = df[df.mid.between(0.005, 0.995)]

say(f"\nMarkets: end-rule {pr[pr.rule=='end'].shape[0]}, twap-rule {pr[pr.rule=='twap'].shape[0]};  quotes used: {len(df)}")
for rule in ["end", "twap"]:
    p = pr[pr.rule == rule]
    say(f"  {rule}-rule markets: Binance proxy agrees with actual resolution -- end spot vs start spot {100*(p.end==p.up).mean():.1f}%, last-60s TWAP vs prior-60s TWAP {100*(p.twap==p.up).mean():.1f}%")

def brier(p, y): return np.mean((p - y) ** 2)
def ll(p, y): p = np.clip(p, 1e-4, 1 - 1e-4); return -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))
say("\nForecast accuracy, out-of-sample, model and market measured at the same instant (lower = better)")
say(f"  {'regime':6s} {'forecast':22s} {'Brier':>7s} {'LogLoss':>8s} {'n':>7s}")
cal = []
for rule in ["end", "twap"]:
    d = df[(df.rule == rule) & df.oos]
    if len(d) < 100: continue
    cands =[("Polymarket mid", d.mid), ("model as posted", d.p_posted)]
    if rule == "twap": cands.append(("model TWAP-adjusted", d.p_twapadj))
    cands.append(("naive const-vol normal", d.p_naive))
    for name, p in cands:
        cal.append((rule, name, brier(p, d.up), ll(p, d.up), len(d)))
        say(f"  {rule:6s} {name:22s} {cal[-1][2]:7.4f} {cal[-1][3]:8.4f} {len(d):7d}")
    # can the model add information to the market? logistic blend
    import numpy.linalg as la
    lg = lambda x: np.log(np.clip(x, 1e-4, 1 - 1e-4) / (1 - np.clip(x, 1e-4, 1 - 1e-4)))
    pm = d.p_twapadj if rule == "twap" else d.p_posted
    X = np.column_stack([np.ones(len(d)), lg(d.mid.values), lg(pm.values)]); y = d.up.values
    w = np.zeros(3)
    for _ in range(50):
        pp = 1 / (1 + np.exp(-X @ w)); g = X.T @ (y - pp); H = (X * (pp * (1 - pp))[:, None]).T @ X
        w += la.solve(H + 1e-6 * np.eye(3), g)
    se = np.sqrt(np.diag(la.inv(H)))
    say(f"  {rule:6s} logistic blend logit(P_up) = {w[0]:+.3f} + {w[1]:.3f}*logit(market) + {w[2]:.3f}*logit(model)   "
        f"(model coef t = {w[2]/se[2]:.1f}; clustered by market this t is overstated)")

def costs(m):
    au = m + HALF_SPREAD; ad = 1 - m + HALF_SPREAD
    return au, ad, au + FEE_C * au * (1 - au), ad + FEE_C * ad * (1 - ad)
def trade(d, pcol, thr, min_tau=0.0):
    d = d[d.tau >= min_tau]
    au, ad, cu, cd = costs(d.mid.values); p = d[pcol].values
    eu, ed = p - cu, (1 - p) - cd
    sig = ((eu >= thr) | (ed >= thr)) & (au < 1) & (ad < 1)
    upside = eu >= ed
    t = d.loc[sig].assign(side=np.where(upside[sig], "up", "down"), cost=np.where(upside, cu, cd)[sig],
                          edge=np.maximum(eu, ed)[sig]).sort_values(["W", "q"]).groupby("W").head(1)
    t["win"] = np.where(t.side == "up", t.up, 1 - t.up); t["pnl"] = t.win - t.cost
    return t

say("\nTrading: $1-payout contracts, first qualifying quote per market, held to settlement.")
say("cost = ask + taker fee.  edge = modeled edge (c).  pnl = realized profit per contract (c).")
say(f"  {'regime':6s} {'sample':6s} {'model':9s} {'thr':>4s} {'trades':>6s} {'win%':>5s} {'cost':>5s} {'edge':>5s} {'pnl':>6s} {'t':>6s} {'ROI%':>6s}  {'pnl 95% CI':>14s}")
res = []
rng = np.random.default_rng(0)
for rule, samp, sel in [("end", "IS", ~df.oos), ("end", "OOS", df.oos), ("twap", "OOS", df.oos)]:
    d = df[(df.rule == rule) & sel]
    for mname, pcol in [("posted", "p_posted")] + ([("twap-adj", "p_twapadj")] if rule == "twap" else []) + [("naive", "p_naive")]:
        for thr in THRESHOLDS:
            t = trade(d, pcol, thr)
            if len(t) < 20: continue
            mu = t.pnl.mean(); tt = mu / t.pnl.std(ddof=1) * np.sqrt(len(t))
            bs = [rng.choice(t.pnl.values, len(t)).mean() for _ in range(1000)]
            lo, hi = np.percentile(bs, [2.5, 97.5])
            row = dict(rule=rule, sample=samp, model=mname, threshold=thr, trades=len(t), win_pct=100 * t.win.mean(),
                       avg_cost=t.cost.mean(), model_edge_c=100 * t.edge.mean(), pnl_c=100 * mu, t_stat=tt,
                       roi_pct=100 * t.pnl.sum() / t.cost.sum(), ci_lo_c=100 * lo, ci_hi_c=100 * hi)
            res.append(row)
            say(f"  {rule:6s} {samp:6s} {mname:9s} {thr:4.2f} {len(t):6d} {row['win_pct']:5.1f} {row['avg_cost']:5.2f} "
                f"{row['model_edge_c']:5.1f} {row['pnl_c']:6.2f} {tt:6.2f} {row['roi_pct']:6.2f}  [{100*lo:5.2f},{100*hi:5.2f}]")

say("\nModeled vs realized edge, all OOS quotes (not one-per-market), best side per quote:")
buck = []
for rule, pcol in [("end", "p_posted"), ("twap", "p_posted"), ("twap", "p_twapadj")]:
    d = df[(df.rule == rule) & df.oos]
    if len(d) < 100: continue
    au, ad, cu, cd = costs(d.mid.values); p = d[pcol].values
    eu, ed = p - cu, (1 - p) - cd; ups = eu >= ed
    edge = np.where(ups, eu, ed); pnl = np.where(ups, d.up - cu, (1 - d.up) - cd)
    g = pd.DataFrame({"b": pd.cut(edge, [-1, 0, .02, .05, .1, .2, 1]), "e": edge, "p": pnl}).groupby("b", observed=True)
    g = g.agg(n=("p", "size"), modeled=("e", "mean"), realized=("p", "mean"))
    say(f"  {rule} / {pcol}")
    for k, v in g.iterrows():
        say(f"    modeled edge {str(k):13s} n={int(v.n):6d}   modeled {100*v.modeled:6.2f}c   realized {100*v.realized:6.2f}c")
        buck.append((rule, pcol, str(k), int(v.n), 100 * v.modeled, 100 * v.realized))

tag = f"lag{LAG}"
pd.DataFrame(res).to_csv(f"{R}/trading_{tag}.csv", index=False)
pd.DataFrame(cal, columns=["rule", "forecast", "brier", "logloss", "n"]).to_csv(f"{R}/accuracy_{tag}.csv", index=False)
pd.DataFrame(buck, columns=["rule", "model", "edge_bucket", "n", "modeled_c", "realized_c"]).to_csv(f"{R}/edge_buckets_{tag}.csv", index=False)
open(f"{R}/summary_{tag}.txt", "w").write("\n".join(out))
