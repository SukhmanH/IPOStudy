"""For every BTC 15m up/down window in [start,end): resolved outcome + 1-min Up-token price history."""
import json, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
start, end, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
def fetch(url):
    for a in range(6):
        try: return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "research-script"}), timeout=30))
        except Exception: time.sleep(1.5 * (a + 1))
    return None
def one(ts):
    ev = fetch(f"https://gamma-api.polymarket.com/events?slug=btc-updown-15m-{ts}")
    if not ev: return None
    m = ev[0]["markets"][0]
    up_tok = json.loads(m["clobTokenIds"])[0]
    prices = json.loads(m.get("outcomePrices") or "[]")
    h = fetch(f"https://clob.polymarket.com/prices-history?market={up_tok}&startTs={ts-300}&endTs={ts+960}&fidelity=1")
    return {"ts": ts, "up_won": prices[0] if prices else None, "closed": m.get("closed"),
            "rule": "twap" if "time-weighted" in m.get("description", "") else "end",
            "fee": m.get("feeSchedule"), "spread": m.get("spread"),
            "volume": m.get("volumeNum"), "hist": (h or {}).get("history", [])}
with ThreadPoolExecutor(8) as ex, open(out, "w") as f:
    for i, r in enumerate(ex.map(one, range(start, end, 900))):
        if r: f.write(json.dumps(r) + "\n")
        if i % 200 == 0: print(i, flush=True)
