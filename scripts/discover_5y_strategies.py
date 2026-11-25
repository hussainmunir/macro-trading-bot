r"""Discover and auto-promote 5-to-8-year walk-forward pattern strategies to data/discovered_5y_strategies.json.

Usage:
    .\.venv\Scripts\python.exe scripts/discover_5y_strategies.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_platform.learning.historical_pattern_engine import discover_and_promote_5y_strategies  # noqa: E402


def main() -> int:
    print("Mining 2018-2026 Crypto & 2011-2026 XAU-USD Gold OHLCV archives across 1d / 4h / 1h / 15m...")
    doc = discover_and_promote_5y_strategies(use_llm_enrichment=True, max_promoted=24)
    print(
        f"Done in {doc['runtime_seconds']}s | Raw bars scanned: {doc['total_raw_bars_scanned']:,} | "
        f"Combos tested: {doc['candidates_tested']} | Walk-forward passing: {doc['passing_before_dedup']} | "
        f"Auto-promoted (deduped): {doc['promoted_count']} "
        f"(XAU-USD: {doc.get('xau_promoted_count', 0)}, CRYPTO: {doc.get('crypto_promoted_count', 0)})"
    )
    for s in doc.get("strategies", []):
        d, v, f = s["discover"], s["validate"], s["final"]
        scope = s.get("asset_scope", "CRYPTO")
        extra = s.get("periods_label", f"{s['coins_profitable']}/{s['coins_traded']} coins")
        print(
            f"  [{scope:7s}] {s['setup_name']:48s} | {s['direction']:5s} RR={s['rr']:.2f} "
            f"| D PF={d['pf']:.2f}(n={d['n']}) V PF={v['pf']:.2f}(n={v['n']}) "
            f"F PF={f['pf']:.2f}(n={f['n']}, WR={f['wr']}%) | {extra}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
