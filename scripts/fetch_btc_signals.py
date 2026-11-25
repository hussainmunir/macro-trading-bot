"""Fetch non-candle BTC data (5y): hourly klines with taker-buy volume, perp funding rate, Fear & Greed index."""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

import pandas as pd

OUT = Path("data/research")
UA = {"User-Agent": "Mozilla/5.0"}


def get(url: str):
    last = None
    for _ in range(4):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25))
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5)
    raise RuntimeError(f"{url}: {last}")


def klines_1h(end_ms: int, start_ms: int) -> pd.DataFrame:
    rows, t = [], start_ms
    while t < end_ms:
        d = get(f"https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1h&startTime={t}&limit=1000")
        if not d:
            break
        rows += [[r[0], float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[7]), int(r[8]), float(r[9])] for r in d]
        t = d[-1][0] + 3_600_000
    return pd.DataFrame(rows, columns=["t", "o", "h", "l", "c", "v", "qv", "trades", "taker_buy_v"])


def funding(start_ms: int) -> pd.DataFrame:
    rows, t = [], start_ms
    for base in ("https://fapi.binance.com", "https://data-api.binance.vision"):
        try:
            while True:
                d = get(f"{base}/fapi/v1/fundingRate?symbol=BTCUSDT&startTime={t}&limit=1000")
                if not d:
                    break
                rows += [[r["fundingTime"], float(r["fundingRate"])] for r in d]
                t = d[-1]["fundingTime"] + 1
                if len(d) < 1000:
                    break
            if rows:
                break
        except Exception as exc:  # noqa: BLE001
            print("funding via", base, "failed:", exc)
    return pd.DataFrame(rows, columns=["t", "funding"])


def main() -> None:
    end = int(get("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1h&limit=1")[0][0]) + 3_600_000
    start = end - int(365.25 * 5 * 86_400_000)
    k = klines_1h(end, start)
    k.to_csv(OUT / "btc_1h_flow_5y.csv", index=False)
    print("klines", len(k))
    f = funding(start)
    f.to_csv(OUT / "btc_funding_5y.csv", index=False)
    print("funding", len(f))
    try:
        g = get("https://api.alternative.me/fng/?limit=0&format=json")["data"]
        pd.DataFrame([[int(x["timestamp"]) * 1000, int(x["value"])] for x in g], columns=["t", "fng"]).sort_values("t").to_csv(OUT / "btc_fng.csv", index=False)
        print("fng", len(g))
    except Exception as exc:  # noqa: BLE001
        print("fng failed:", exc)


if __name__ == "__main__":
    main()
