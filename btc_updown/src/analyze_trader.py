"""Summarize antsaslyku's last ~30 days of Polymarket activity: what they trade, when, at what prices,
and realized P&L per market (buys/sells vs redemptions; fees estimated at 0.07*p*(1-p) on buys)."""
import json, re, numpy as np, pandas as pd
a = pd.DataFrame(json.load(open("data/trader_activity.json")))
a = a[a.timestamp >= 1793491200]  # Nov 1 2026 onward
print("activity types:", a.type.value_counts().to_dict())
t = a[a.type == "TRADE"].copy()
t["asset"] = t.slug.str.extract(r"^([a-z]+)-updown")[0].fillna("other")
t["tf"] = t.slug.str.extract(r"updown-(\w+?)-\d+")[0].fillna("other")
t["wstart"] = t.slug.str.extract(r"-(\d{10})$")[0].astype(float)
t["tf_s"] = t.tf.map({"5m": 300, "15m": 900, "1h": 3600, "4h": 14400}).astype(float)
t["sec_left"] = t.wstart + t.tf_s - t.timestamp
print(f"\nTrades: {len(t)}, buy notional ${t[t.side=='BUY'].usdc_size.sum():,.0f}, sell notional ${t[t.side=='SELL'].usdc_size.sum():,.0f}")
print("\nBy market type (buy notional $):")
print(t[t.side == "BUY"].groupby(["asset", "tf"]).usdc_size.agg(["count", "sum"]).sort_values("sum", ascending=False).head(10).round(0).to_string())
b = t[t.side == "BUY"]
print("\nBuy fill price distribution (share-weighted):")
print(pd.cut(b.price, [0, .2, .4, .5, .6, .7, .8, .9, .95, 1.0]).value_counts(normalize=True).sort_index().round(3).to_string())
print("\nSeconds left in window at buy (15m markets): ", b[b.tf == "15m"].sec_left.describe(percentiles=[.1, .25, .5, .75, .9]).round(0).to_dict())
print("Seconds left in window at buy (5m markets):  ", b[b.tf == "5m"].sec_left.describe(percentiles=[.1, .25, .5, .75, .9]).round(0).to_dict())
print("Median trade size $", round(b.usdc_size.median(), 2), " mean $", round(b.usdc_size.mean(), 2))
# P&L per (market, outcome): -buys + sells + redeems - est. fees
b_fee = (0.07 * b.price * (1 - b.price) * b["size"]).groupby(b.condition_id).sum()
flows = t.assign(f=np.where(t.side == "BUY", -t.usdc_size, t.usdc_size)).groupby("condition_id").f.sum()
red = a[a.type == "REDEEM"].groupby("condition_id").usdc_size.sum()
m = pd.DataFrame({"flow": flows}).join(red.rename("redeem")).join(b_fee.rename("fee")).fillna(0)
m["pnl"] = m.flow + m.redeem - m.fee
m["cost"] = (-t[t.side == "BUY"].groupby("condition_id").usdc_size.sum()).reindex(m.index).fillna(0).abs()
# exclude markets possibly not yet redeemed (last 2 hours)
recent = t.groupby("condition_id").timestamp.max() > a.timestamp.max() - 7200
m = m[~recent.reindex(m.index).fillna(False)]
print(f"\nMarkets settled: {len(m)}, total est. P&L ${m.pnl.sum():,.0f} on ${m.cost.sum():,.0f} bought "
      f"=> {100*m.pnl.sum()/m.cost.sum():.2f}% return on capital deployed (after est. fees ${m.fee.sum():,.0f})")
print(f"Win rate (market-level P&L>0): {100*(m.pnl>0).mean():.1f}%;  median market P&L ${m.pnl.median():.2f}")
print("Largest single-market gains $:", m.pnl.nlargest(3).round(0).tolist(), " losses $:", m.pnl.nsmallest(3).round(0).tolist())
daily = t.assign(d=pd.to_datetime(t.timestamp, unit="s").dt.date)
# P&L by day
mk_day = t.groupby("condition_id").timestamp.min().pipe(lambda s: pd.to_datetime(s, unit="s").dt.date)
dd = m.join(mk_day.rename("day")).groupby("day").pnl.sum()
print(f"Daily P&L: {len(dd)} days, positive on {(dd>0).sum()}, mean ${dd.mean():,.0f}, sd ${dd.std():,.0f}, worst ${dd.min():,.0f}")
