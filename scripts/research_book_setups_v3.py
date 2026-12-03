"""Walk-forward test of the NEW ebook setups (Dec 2026, round 3) with the same harness as v2.

N1 Inversion FVG, N2 SMT divergence (BTC/ETH/SOL), N3 Inducement sweep, plus S4 CHoCH+OTE for reference.
Generators live in src/trading_platform/strategies/book_setups.py, the code the shadow logger runs live.
Costs, grid, folds and metrics are imported from research_ebook_strategies_v2.py (0.16% round trip + funding).

Usage:  python scripts/research_book_setups_v3.py   -> data/book_setups_v3.json
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import research_ebook_strategies_v2 as v2  # noqa: E402
from research_ebook_concepts import klines  # noqa: E402
from trading_platform.strategies import book_setups as bs  # noqa: E402

DAYS = v2.INTRADAY_DAYS


def wf(name: str, folds: int = 4, cost_mult: float = 1.0) -> dict:
    spec = bs.SHADOW_SETUPS[name]
    oos_all, per_sym, chosen = [], {}, []
    for sym in spec["symbols"]:
        bars = klines(sym, spec["tf"], DAYS)
        ref = klines(spec["ref"][sym], spec["tf"], DAYS) if spec.get("ref") else None
        sigs = list(spec["fn"](bars, ref)) if ref else list(spec["fn"](bars))
        n = len(bars)
        edges = [bars[int(n * f / (folds + 1))][0] for f in range(1, folds + 1)] + [float("inf")]
        sym_oos = []
        for f in range(folds):
            train_end, test_end = edges[f], edges[f + 1]
            best, best_e = None, -9.0
            for p in v2.GRID:
                tr = [v2.simulate(bars, sym, s, p, 0.25) for s in sigs if bars[s[0]][0] < train_end]
                tr = [r for _, r in (t for t in tr if t)]
                if len(tr) >= 20 and sum(tr) / len(tr) > best_e:
                    best, best_e = p, sum(tr) / len(tr)
            if best is None:
                continue
            chosen.append(best)
            sym_oos += [t for t in (v2.simulate(bars, sym, s, best, 0.25) for s in sigs
                                    if train_end <= bars[s[0]][0] < test_end) if t]
        per_sym[sym] = v2.metrics(sym_oos)
        oos_all += sym_oos
    return {"oos": v2.metrics(oos_all), "per_symbol": per_sym,
            "params_chosen": sorted({f"{a}/{b:.1%}" for a, b in chosen})}


def gross(name: str) -> dict:
    """Same walk-forward at zero cost: is there any raw edge at all?"""
    saved_fee, saved_sp, saved_f = v2.FEE_RT, dict(v2.SPREAD_SLIP_RT), v2.FUNDING_PER_8H
    v2.FEE_RT, v2.FUNDING_PER_8H = 0.0, 0.0
    v2.SPREAD_SLIP_RT.clear()
    v2.SPREAD_SLIP_RT.update({s: 0.0 for s in v2.SYMBOLS})
    try:
        return wf(name)["oos"]
    finally:
        v2.FEE_RT, v2.FUNDING_PER_8H = saved_fee, saved_f
        v2.SPREAD_SLIP_RT.clear()
        v2.SPREAD_SLIP_RT.update(saved_sp)


def main() -> None:
    out = {"generated_at": datetime.now(UTC).isoformat(), "days": DAYS,
           "costs": "0.10% fee + 0.06% spread/slip per round trip + 0.01%/8h funding", "setups": {}}
    for name in bs.SHADOW_SETUPS:
        r = wf(name)
        r["oos_gross"] = gross(name)
        out["setups"][name] = r
        o = r["oos"]
        print(f"{name:28s} n={o.get('n')} wr={o.get('win_rate')} PF={o.get('profit_factor')} "
              f"E={o.get('expectancy_r')}R  gross E={r['oos_gross'].get('expectancy_r')}R", flush=True)
        for s, m in r["per_symbol"].items():
            print(f"    {s:9s} n={m.get('n')} E={m.get('expectancy_r')} PF={m.get('profit_factor')}", flush=True)
    (ROOT / "data" / "book_setups_v3.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
