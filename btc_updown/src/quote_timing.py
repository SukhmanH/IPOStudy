"""When does a Polymarket prices-history snapshot 'know' about BTC moves?
For consecutive snapshots (q1,q2) in the same window, regress the change in the market-implied
z-score on the BTC log return over [q1-L, q2-L] for a range of offsets L. The L with the best fit
is the snapshot's effective information time. If the fit peaks at L>0, snapshots are stale
relative to their stamp (a strategy using BTC at q-2s would enjoy look-ahead)."""
import json, numpy as np
from scipy import stats
START = 1780185600
px = np.load("data/btc_1s.npy"); lp = np.log(px)
pairs = []
for line in open("data/pm_all.jsonl"):
    m = json.loads(line); h = m["hist"]; W = m["ts"]
    for a, b in zip(h, h[1:]):
        if W + 30 <= a["t"] and b["t"] <= W + 840 and 0.03 < a["p"] < 0.97 and 0.03 < b["p"] < 0.97:
            pairs.append((a["t"], b["t"], a["p"], b["p"]))
P = np.array(pairs); q1, q2 = P[:, 0].astype(int), P[:, 1].astype(int)
dz = stats.norm.ppf(P[:, 3]) - stats.norm.ppf(P[:, 2])
print(f"{len(P)} consecutive quote pairs")
print(" offset L (s)   corr(dz, BTC return over [q1-L, q2-L])")
best = None
for L in [-20, -10, -5, -2, 0, 2, 5, 10, 15, 20, 30, 45, 60]:
    r = lp[q2 - L - START] - lp[q1 - L - START]
    c = np.corrcoef(dz, r)[0, 1]
    best = max(best or (c, L), (c, L))
    print(f"   {L:5d}        {c:.4f}")
print("peak at L =", best[1], "s")
