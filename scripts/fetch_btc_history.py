"""Download BTCUSDT 5-minute candles (default 5 years) from Binance public klines into data/research/btc_5m_5y.csv."""
from __future__ import annotations

import csv
import json
import sys
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

OUT = Path("data/research/btc_5m_5y.csv")
BASES = ["https://data-api.binance.vision", "https://api.binance.com"]


def get(url: str) -> list:
    last = None
    for _ in range(4):
        for b in BASES:
            try:
                req = urllib.request.Request(b + url, headers={"User-Agent": "Mozilla/5.0"})
                return json.load(urllib.request.urlopen(req, timeout=20))
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(1)
    raise RuntimeError(last)


def main() -> None:
    years = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    # anchor on the exchange's newest candle, not this machine's clock
    end = int(get("/api/v3/klines?symbol=BTCUSDT&interval=5m&limit=1")[0][0]) + 300_000
    start = end - int(365.25 * years * 86_400_000)
    print("range", datetime.fromtimestamp(start / 1000, UTC).date(), "->", datetime.fromtimestamp(end / 1000, UTC).date(), flush=True)
    rows: list[list] = []
    t = start
    while t < end:
        data = get(f"/api/v3/klines?symbol=BTCUSDT&interval=5m&startTime={t}&limit=1000")
        if not data:
            break
        rows.extend([[r[0], r[1], r[2], r[3], r[4], r[5]] for r in data])
        t = data[-1][0] + 300_000
        if len(rows) % 50_000 < 1000:
            print(len(rows), datetime.fromtimestamp(data[-1][0] / 1000, UTC).date(), flush=True)
        time.sleep(0.05)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["t", "o", "h", "l", "c", "v"])
        w.writerows(rows)
    print("saved", len(rows), "candles ->", OUT)


if __name__ == "__main__":
    main()
