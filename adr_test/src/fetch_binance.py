"""
fetch_binance.py -- Binance USD-M perpetual 1-minute klines (with taker-buy volume) from
data.binance.vision, 2021-01 .. 2026-10, for BTCUSDT and ETHUSDT.

Each monthly zip is downloaded into its own new directory, verified against the published
SHA-256 .CHECKSUM, then parsed.  Run with:  python3 -I adr_test/src/fetch_binance.py
Out (git-ignored): adr_test/data/cache/<SYMBOL>_1m.parquet ; log: adr_test/data/fetch_log.csv
"""

import hashlib
import io
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
RAW, CACHE = ROOT / "data" / "raw", ROOT / "data" / "cache"
CACHE.mkdir(parents=True, exist_ok=True)
BASE = "https://data.binance.vision/data/futures/um/monthly/klines/{s}/1m/{s}-1m-{m}.zip"
COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume",
        "trades", "taker_buy_volume", "taker_buy_quote_volume", "ignore"]
MONTHS = [p.strftime("%Y-%m") for p in pd.period_range("2021-01", "2026-10", freq="M")]


def fetch(sym: str, month: str) -> tuple[str, str, str]:
    d = RAW / sym / month
    out = d / f"{sym}-1m-{month}.parquet"
    if out.exists():
        return sym, month, "cached"
    d.mkdir(parents=True, exist_ok=True)
    url = BASE.format(s=sym, m=month)
    for attempt in range(4):
        try:
            z = requests.get(url, timeout=120)
            c = requests.get(url + ".CHECKSUM", timeout=60)
            if z.status_code != 200 or c.status_code != 200:
                return sym, month, f"http {z.status_code}/{c.status_code}"
            want = c.text.split()[0].strip().lower()
            got = hashlib.sha256(z.content).hexdigest()
            if want != got:
                return sym, month, "checksum mismatch"
            with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
                name = [n for n in zf.namelist() if n.endswith(".csv")][0]
                raw = zf.read(name).decode()
            first = raw.split("\n", 1)[0]
            df = pd.read_csv(io.StringIO(raw), header=0 if first.startswith("open_time") else None)
            df.columns = COLS
            df = df.drop(columns=["ignore", "close_time"])
            for col in ["open", "high", "low", "close", "volume", "quote_volume", "taker_buy_volume",
                        "taker_buy_quote_volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
            df.to_parquet(out, index=False)
            return sym, month, f"ok {len(df)} rows"
        except Exception as e:  # network hiccup
            err = repr(e)[:80]
    return sym, month, "error " + err


def main() -> None:
    jobs = [(s, m) for s in ["BTCUSDT", "ETHUSDT"] for m in MONTHS]
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = list(ex.map(lambda a: fetch(*a), jobs))
    log = pd.DataFrame(res, columns=["symbol", "month", "status"])
    log.to_csv(ROOT / "data" / "fetch_log.csv", index=False)
    print(log["status"].str.split().str[0].value_counts().to_dict(), flush=True)
    for sym in ["BTCUSDT", "ETHUSDT"]:
        parts = [pd.read_parquet(p) for p in sorted((RAW / sym).glob("*/*.parquet"))]
        df = pd.concat(parts, ignore_index=True).drop_duplicates("open_time").sort_values("open_time")
        # some newer files use microsecond timestamps; normalise to milliseconds
        df.loc[df["open_time"] > 1e14, "open_time"] //= 1000
        df["ts"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
        df.to_parquet(CACHE / f"{sym}_1m.parquet", index=False)
        print(sym, len(df), df["ts"].min(), df["ts"].max(), flush=True)


if __name__ == "__main__":
    sys.exit(main())
