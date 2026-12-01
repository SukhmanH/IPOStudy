"""Pull a Polymarket wallet's activity (trades + redeems) via data-api v2, newest first."""
import json, sys, time, urllib.request, urllib.parse
W = sys.argv[1]; out = sys.argv[2]; since = int(sys.argv[3])  # unix ts lower bound
base = "https://data-api.polymarket.com/v2/activity"
cursor, rows = None, []
while True:
    q = {"user": W, "limit": 500}
    if cursor: q["cursor"] = cursor
    for attempt in range(5):
        try:
            d = json.load(urllib.request.urlopen(urllib.request.Request(base + "?" + urllib.parse.urlencode(q), headers={"User-Agent": "research-script"}), timeout=30)); break
        except Exception as e:
            time.sleep(2 ** attempt)
    else:
        raise SystemExit("failed")
    batch = d["data"]; rows += batch
    oldest = min(r["timestamp"] for r in batch) if batch else 0
    print(len(rows), oldest, flush=True)
    cursor = d.get("pagination", {}).get("next_cursor")
    if not batch or not cursor or oldest < since or len(rows) > 400000: break
json.dump(rows, open(out, "w"))
