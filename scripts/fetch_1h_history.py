"""Fetch full 1h kline history (2018 -> now) for the bot's 10 crypto coins from Binance's public API.

Output: data/research/klines_1h_full/<SYMBOL>.json  rows = [open_ms, o, h, l, c, v]
Used by scripts/research_intraday_trend.py (needs bull AND bear years, not just the last 2).
"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

OUT = Path("data/research/klines_1h_full")
SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "LINKUSDT", "AVAXUSDT", "NEARUSDT"]
START = 1514764800000  # 2018-01-01


def fetch(sym: str) -> list[list[float]]:
    rows: list[list[float]] = []
    start = START
    while True:
        url = f"https://api.binance.com/api/v3/klines?symbol={sym}&interval=1h&startTime={start}&limit=1000"
        for attempt in range(5):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "research-client"}), timeout=30) as r:
                    batch = json.loads(r.read())
                break
            except Exception as exc:  # noqa: BLE001
                print(sym, "retry", attempt, exc, flush=True)
                time.sleep(2 + attempt * 3)
        else:
            raise RuntimeError(f"failed {sym} at {start}")
        if not batch:
            break
        rows += [[int(b[0]), float(b[1]), float(b[2]), float(b[3]), float(b[4]), float(b[5])] for b in batch]
        start = int(batch[-1][0]) + 3600_000
        if len(batch) < 1000:
            break
        time.sleep(0.12)
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for s in SYMS:
        f = OUT / f"{s}.json"
        if f.exists():
            print(s, "cached", flush=True)
            continue
        rows = fetch(s)
        rows = rows[:-1]  # drop the forming bar
        f.write_text(json.dumps(rows))
        print(s, len(rows), flush=True)


if __name__ == "__main__":
    main()
