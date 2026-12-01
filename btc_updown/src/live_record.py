"""Record the live Polymarket BTC 15m order book (best bid/ask + size) and Coinbase BTC-USD at ~1 Hz
for one full window, to measure (a) how fast the real book follows BTC and (b) how the
prices-history snapshots compare to the live book. Output: data/live_<W>.csv"""
import json, time, csv, urllib.request
from concurrent.futures import ThreadPoolExecutor
UA = {"User-Agent": "research-script"}
def get(u):
    try: return json.load(urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=5))
    except Exception: return None
W = (int(time.time()) // 900 + 1) * 900
ev = get(f"https://gamma-api.polymarket.com/events?slug=btc-updown-15m-{W}")
tok = json.loads(ev[0]["markets"][0]["clobTokenIds"])[0]
print("window", W, "token", tok[:12], flush=True)
ex = ThreadPoolExecutor(2)
with open(f"data/live_{W}.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["t", "btc", "bid", "ask", "bid_sz", "ask_sz", "ask_depth_3c"])
    while time.time() < W + 905:
        t = time.time()
        fb = ex.submit(get, f"https://clob.polymarket.com/book?token_id={tok}")
        fc = ex.submit(get, "https://api.exchange.coinbase.com/products/BTC-USD/ticker")
        b, c = fb.result(), fc.result()
        if b and c and b.get("bids") and b.get("asks"):
            bids = sorted(((float(x["price"]), float(x["size"])) for x in b["bids"]), reverse=True)
            asks = sorted((float(x["price"]), float(x["size"])) for x in b["asks"])
            depth = sum(p * s for p, s in asks if p <= asks[0][0] + 0.03)
            w.writerow([round(t, 2), c["price"], bids[0][0], asks[0][0], bids[0][1], asks[0][1], round(depth, 2)]); f.flush()
        time.sleep(max(0, 1 - (time.time() - t)))
print("done", flush=True)
