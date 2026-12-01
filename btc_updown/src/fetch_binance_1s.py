"""Binance spot BTCUSDT 1-second closes from data.binance.vision daily archives -> data/btc_1s.npy
(float64 array indexed by second since START; NaN where missing)."""
import io, sys, zipfile, datetime as dt, urllib.request, numpy as np
from concurrent.futures import ThreadPoolExecutor
START, END, out = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
arr = np.full(END - START, np.nan)
def day(ts):
    d = dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")
    url = f"https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1s/BTCUSDT-1s-{d}.zip"
    for a in range(5):
        try:
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "research-script"}), timeout=60).read()))
            raw = np.loadtxt(z.open(z.namelist()[0]), delimiter=",", usecols=(0, 4), ndmin=2)
            t = raw[:, 0]; t = np.where(t > 1e14, t / 1e6, t / 1e3)       # us or ms timestamps
            return t.astype(np.int64), raw[:, 1]
        except Exception as e:
            err = e
    print("FAILED", d, err, flush=True); return None
with ThreadPoolExecutor(6) as ex:
    for k, res in enumerate(ex.map(day, range(START, END, 86400))):
        if res is None: continue
        t, c = res; ok = (t >= START) & (t < END); arr[t[ok] - START] = c[ok]
        if k % 20 == 0: print(k, flush=True)
np.save(out, arr); print("coverage", np.isfinite(arr).mean())
