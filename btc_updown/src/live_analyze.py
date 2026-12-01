"""Compare the live Polymarket book (recorded at 1 Hz) with BTC and with the prices-history snapshots.
1. Lead/lag: correlation of changes in the live book mid (probit scale) with BTC returns at offsets.
2. Snapshot timing: which live-book time does each prices-history snapshot match best?
3. Liquidity at the ask."""
import sys, json, urllib.request, numpy as np, pandas as pd
from scipy import stats
W = int(sys.argv[1])
d = pd.read_csv(f"data/live_{W}.csv")
d = d[(d.t >= W + 20) & (d.t <= W + 870)].copy()
d["mid"] = (d.bid + d.ask) / 2
d["ts"] = d.t.round().astype(int)
s = d.groupby("ts").last().reindex(range(d.ts.min(), d.ts.max() + 1)).ffill()
z = stats.norm.ppf(s.mid.clip(0.02, 0.98)); lb = np.log(s.btc.values)
out = []
def say(x): print(x); out.append(x)
say(f"Live window {W}: {len(d)} book samples; median spread {100*(d.ask-d.bid).median():.1f}c")
say("Lead/lag, live book vs Coinbase BTC (10-second changes): corr(dz[t, t+10], dBTC[t-L, t+10-L])")
best = (-1, None)
for L in [-5, -2, 0, 1, 2, 3, 5, 8, 10, 15, 20, 30]:
    i = np.arange(max(L, 0) + 1, len(z) - 10 - max(-L, 0))
    dz = z[i + 10] - z[i]; dr = lb[i + 10 - L] - lb[i - L]
    ok = np.isfinite(dz) & np.isfinite(dr)
    c = np.corrcoef(dz[ok], dr[ok])[0, 1]; best = max(best, (c, L))
    say(f"   L={L:3d}s  corr={c:.3f}")
say(f"  -> live book best explained by BTC {best[1]}s earlier")
tok = None
ev = json.load(urllib.request.urlopen(urllib.request.Request(f"https://gamma-api.polymarket.com/events?slug=btc-updown-15m-{W}", headers={"User-Agent": "r"})))
tok = json.loads(ev[0]["markets"][0]["clobTokenIds"])[0]
h = json.load(urllib.request.urlopen(urllib.request.Request(f"https://clob.polymarket.com/prices-history?market={tok}&startTs={W}&endTs={W+900}&fidelity=1", headers={"User-Agent": "r"})))["history"]
say(f"prices-history snapshots in window: {len(h)}")
say("Snapshot vs live-book mid at stamp+offset: mean |diff| (c)")
for off in [-30, -20, -15, -10, -5, -2, 0, 2, 5]:
    diffs = [abs(x["p"] - s.mid.get(x["t"] + off, np.nan)) for x in h if (x["t"] + off) in s.index]
    say(f"   offset {off:4d}s  {100*np.nanmean(diffs):.2f}c  (n={len(diffs)})")
say(f"Best ask size: median {d.ask_sz.median():.0f} shares (~${(d.ask_sz*d.ask).median():.0f}); "
    f"depth within 3c of best ask: median ${d.ask_depth_3c.median():.0f}")
open(f"results/live_{W}.txt", "w").write("\n".join(out))
