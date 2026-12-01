"""Coinbase BTC-USD 1-minute candles -> data/btc_1m.csv (ts,open,high,low,close,volume)."""
import csv, json, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
start, end, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
def get(s):
    e = min(s + 300 * 60, end)
    url = f"https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60&start={s}&end={e - 60}"
    for a in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "research-script"})
            return json.load(urllib.request.urlopen(req, timeout=30))
        except Exception:
            time.sleep(1.5 * (a + 1))
    print("FAILED", s, flush=True); return []
chunks = list(range(start, end, 300 * 60)); rows = {}
with ThreadPoolExecutor(4) as ex:
    for i, res in enumerate(ex.map(get, chunks)):
        for t, lo, hi, op, cl, v in res: rows[t] = (op, hi, lo, cl, v)
        if i % 100 == 0: print(i, len(chunks), flush=True)
with open(out, "w", newline="") as f:
    w = csv.writer(f); w.writerow(["ts", "open", "high", "low", "close", "volume"])
    for t in sorted(rows): w.writerow([t, *rows[t]])
print("rows", len(rows))
