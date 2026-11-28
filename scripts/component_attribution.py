"""Which parts of the bot actually help?  Attribution of live paper results to each analysis component.

For every closed trade in data/trades_ledger.json:
  * decision_context votes (recorded from 2026-11-29): per component, win rate and average R when it
    AGREED with the trade vs when it DISAGREED.  A useful component shows agree >> disagree.
  * prediction features (recorded since 2026-11-16): split at the median; compares the top half with the bottom half.
  * categorical slices: setup, lane, timeframe, domain agent, regime, exit trigger, direction.

Verdicts need n >= MIN_N on both sides; otherwise "insufficient data".
Usage:  python scripts/component_attribution.py [--since 2026-11-20]
Writes data/research/component_attribution.json and .md
"""
from __future__ import annotations

import argparse
import json
import re
import statistics as st
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LEDGER = REPO / "data" / "trades_ledger.json"
OUT_JSON = REPO / "data" / "research" / "component_attribution.json"
OUT_MD = REPO / "data" / "research" / "component_attribution.md"
MIN_N = 15


def r_of(t: dict) -> float | None:
    try:
        risk = float(t.get("initial_risk_usd") or 0)
        return float(t["realized_pnl"]) / risk if risk > 0 else None
    except (TypeError, ValueError, KeyError):
        return None


def summ(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    pnl = [float(t.get("realized_pnl") or 0) for t in rows]
    rs = [x for x in (r_of(t) for t in rows) if x is not None]
    w, l = sum(p for p in pnl if p > 0), -sum(p for p in pnl if p < 0)
    return {"n": len(rows), "win_rate": round(sum(p > 0 for p in pnl) / len(rows) * 100, 1),
            "avg_r": round(st.mean(rs), 3) if rs else None, "net_usd": round(sum(pnl), 2),
            "pf": round(w / l, 2) if l > 0 else None}


def verdict(a: dict, b: dict) -> str:
    if a.get("n", 0) < MIN_N or b.get("n", 0) < MIN_N:
        return "insufficient data"
    dw = a["win_rate"] - b["win_rate"]
    dr = (a.get("avg_r") or 0) - (b.get("avg_r") or 0)
    if dw >= 8 and dr > 0.1:
        return "HELPS"
    if dw <= -8 and dr < -0.1:
        return "HURTS (anti-predictive)"
    return "no measurable edge"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="")
    a = ap.parse_args()
    raw = json.loads(LEDGER.read_text(encoding="utf-8"))
    trades = raw if isinstance(raw, list) else raw.get("trades", [])
    trades = [t for t in trades if str(t.get("close_time", "")) >= a.since]
    out: dict = {"trades": len(trades), "overall": summ(trades), "votes": {}, "features": {}, "slices": {}}

    ctx = [t for t in trades if isinstance(t.get("decision_context"), dict)]
    out["trades_with_context"] = len(ctx)
    comps = sorted({k for t in ctx for k in (t["decision_context"].get("votes") or {})})
    for c in comps:
        g = {1: [], 0: [], -1: []}
        for t in ctx:
            g[int((t["decision_context"].get("votes") or {}).get(c, 0))].append(t)
        ag, ne, di = summ(g[1]), summ(g[0]), summ(g[-1])
        out["votes"][c] = {"agree": ag, "neutral": ne, "disagree": di, "verdict": verdict(ag, di)}
    # number of agreeing components
    buckets = defaultdict(list)
    for t in ctx:
        n = int(t["decision_context"].get("agree", 0)) - int(t["decision_context"].get("disagree", 0))
        buckets["net <= 0" if n <= 0 else ("net 1-2" if n <= 2 else "net >= 3")].append(t)
    out["slices"]["net_component_agreement"] = {k: summ(v) for k, v in sorted(buckets.items())}

    pred = [t for t in trades if isinstance((t.get("prediction") or {}).get("features"), dict)]
    out["trades_with_features"] = len(pred)
    fkeys = sorted({k for t in pred for k in t["prediction"]["features"]})
    for f in fkeys:
        vals = [(float(t["prediction"]["features"].get(f) or 0.0), t) for t in pred]
        xs = sorted(v for v, _ in vals)
        if len(set(xs)) <= 1:
            out["features"][f] = {"verdict": "DEAD (constant value - input never varies)", "value": xs[0] if xs else None}
            continue
        med = xs[len(xs) // 2]
        hi = [t for v, t in vals if v > med]
        lo = [t for v, t in vals if v <= med]
        if not hi:  # median is the max (e.g. a mostly-1 binary flag): split max vs the rest
            hi = [t for v, t in vals if v >= med]
            lo = [t for v, t in vals if v < med]
        H, L = summ(hi), summ(lo)
        out["features"][f] = {"median": round(med, 4), "high_half": H, "low_half": L, "verdict": verdict(H, L)}

    for name, key in {
        "setup": lambda t: t.get("setup"), "lane": lambda t: t.get("lane"), "timeframe": lambda t: t.get("timeframe"),
        "domain_agent": lambda t: t.get("domain_agent"), "regime": lambda t: t.get("regime"),
        "direction": lambda t: t.get("action"),
        "exit_trigger": lambda t: re.split(r"[ (:]", str(t.get("trigger")))[0],
        "ai_gate_model": lambda t: ((t.get("decision_context") or {}).get("ai_gate") or {}).get("model"),
    }.items():
        g = defaultdict(list)
        for t in trades:
            k = key(t)
            if k is not None:
                g[str(k)].append(t)
        out["slices"][name] = dict(sorted(((k, summ(v)) for k, v in g.items()), key=lambda kv: -kv[1]["n"]))

    OUT_JSON.write_text(json.dumps(out, indent=2), encoding="utf-8")
    OUT_MD.write_text(render(out), encoding="utf-8")
    print(render(out))


def _row(name: str, s: dict) -> str:
    return f"| {name} | {s.get('n', 0)} | {s.get('win_rate', '')} | {s.get('avg_r', '')} | {s.get('net_usd', '')} | {s.get('pf', '')} |"


def render(o: dict) -> str:
    ov = o["overall"]
    L = ["# Component attribution (live paper ledger)", "",
         f"{o['trades']} trades: win rate {ov.get('win_rate')}%, avg {ov.get('avg_r')}R, net ${ov.get('net_usd')}. "
         f"{o['trades_with_context']} carry component votes; {o['trades_with_features']} carry prediction features. "
         f"Verdicts need >= {MIN_N} trades on both sides.", ""]
    if o["votes"]:
        L += ["## Component votes (agree vs disagree with the trade)", "",
              "| component | agree n / win% / avgR | disagree n / win% / avgR | verdict |", "|---|---|---|---|"]
        for c, v in o["votes"].items():
            ag, di = v["agree"], v["disagree"]
            L.append(f"| {c} | {ag.get('n', 0)} / {ag.get('win_rate', '-')} / {ag.get('avg_r', '-')} | "
                     f"{di.get('n', 0)} / {di.get('win_rate', '-')} / {di.get('avg_r', '-')} | {v['verdict']} |")
        L.append("")
    L += ["## Prediction features (top half vs bottom half)", "", "| feature | high n / win% / avgR | low n / win% / avgR | verdict |",
          "|---|---|---|---|"]
    for f, v in o["features"].items():
        if "high_half" not in v:
            L.append(f"| {f} | - | - | {v['verdict']} |")
            continue
        H, Lo = v["high_half"], v["low_half"]
        L.append(f"| {f} | {H['n']} / {H['win_rate']} / {H['avg_r']} | {Lo['n']} / {Lo['win_rate']} / {Lo['avg_r']} | {v['verdict']} |")
    for name, rows in o["slices"].items():
        if not rows:
            continue
        L += ["", f"## By {name}", "", "| value | n | win% | avg R | net $ | PF |", "|---|---|---|---|---|---|"]
        L += [_row(k, s) for k, s in rows.items()]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
