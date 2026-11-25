"""Replay what the bot ACTUALLY trades today: the offline validator with the setup policy applied.

scripts/validate_setups.py runs with ignore_policy=True and takes the FIRST candidate setup per
bar, so setups late in the candidate list (TrendContinuation, the flag patterns, ...) are shadowed
by earlier, already-disabled ones and never get measured -- yet with the policy applied live they
are exactly the ones that trade. This wrapper runs the same replay with the policy enforced, so the
"residual" live mix gets a real sample. Same data, costs and exit logic as the main validator.

Output: data/research/setup_validation_live_mix.{json,md} (+ _trades.json)
Usage:  python scripts/validate_live_mix.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import validate_setups as vs  # noqa: E402

_orig = vs.sa.evaluate_entry_timing


def _as_live(*args, **kwargs):
    kwargs["ignore_policy"] = False
    return _orig(*args, **kwargs)


def main() -> None:
    vs.sa.evaluate_entry_timing = _as_live
    vs.CACHE_MAX_AGE_HOURS = 1e9  # read-only on the kline cache: never race the research service's refresh
    out = vs.REPO_ROOT / "data" / "research"
    vs.OUT_JSON = out / "setup_validation_live_mix.json"
    vs.OUT_MD = out / "setup_validation_live_mix.md"
    vs.OUT_TRADES_JSON = out / "setup_validation_live_mix_trades.json"
    vs.main()


if __name__ == "__main__":
    main()
