"""AI Final Pre-Trade Confirmation Gate using Claude (Primary) with Groq LLM (Fallback).

Consulted right before executing an autonomous trade to verify whether the
setup, Kronos 30m forecast, regime, momentum, and risk/reward justify entering right now.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Any, Callable

from trading_platform.agents import ai_model_policy, ai_status, claude_budget

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass


@dataclass
class AITradeDecision:
    approved: bool
    reason: str
    model_used: str
    latency_ms: float
    fallback: bool = False
    size_multiplier: float = 1.0
    confidence_pct: float = 75.0


_decision_cache: dict[str, tuple[AITradeDecision, float]] = {}
_CACHE_TTL_SEC = 60.0


_SYSTEM_PROMPT = (
    "You are a disciplined quantitative risk manager guarding live capital. "
    "Evaluate the setup, multi-agent pipeline votes (Swarm consensus, Research Debate, Hummingbot confluence, Risk Committee), "
    "Kronos 30m foundation-model forecast, HTF trend, orderflow (CVD/OBI), R:R, and recent lessons. "
    "Score your setup confidence from 0 to 100 in `confidence_pct`. "
    "Reject (approve: false, confidence_pct < 60) if: (1) R:R < 1.25, (2) Kronos 30m forecast strongly opposes the trade direction, "
    "(3) momentum/RSI/CVD clearly show chasing an exhausted top/bottom without agent confirmation, or (4) setup lacks high confidence (< 60%). "
    "When approving, set size_multiplier between 0.5 (cautious/borderline) and 1.25 (A+ alignment). "
    "Respond ONLY with valid JSON: "
    '{"approve": true, "confidence_pct": 78, "size_multiplier": 1.0, "reason": "short 1-sentence explanation"} '
    'or {"approve": false, "confidence_pct": 35, "size_multiplier": 0.0, "reason": "short 1-sentence explanation"}.'
)


@claude_budget.metered
@ai_status.tracked('claude', 1, 3)
def _call_anthropic(
    prompt: str,
    model: str,
    api_key: str,
    base_url: str = "https://api.fableaiapi.com",
    timeout: float = 5.0,
    system: str | None = None,
    max_tokens: int = 110,
) -> str:
    url = base_url.rstrip("/") + "/v1/messages"
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": 0.1,
        "system": system or _SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
            "User-Agent": "MacroTradingBot/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    claude_budget.note_usage(claude_budget.current_purpose(), data.get("usage"))
    parts = [b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text"]
    return "".join(parts).strip()


@ai_status.tracked('openai_compat', 1, 3)
def _call_openai_compat(
    prompt: str,
    model: str,
    api_key: str,
    base_url: str = "https://freemodel.in",
    timeout: float = 7.5,
) -> str:
    url = base_url.rstrip("/") + "/v1/chat/completions"
    is_nvidia = "nvidia.com" in base_url.lower()
    is_mistral_reasoning = "mistral-large-4" in model.lower()
    is_nemotron = "nemotron" in model.lower()
    req_timeout = max(timeout, 15.0) if (is_nvidia or is_mistral_reasoning or is_nemotron) else timeout
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 512 if (is_nvidia or is_mistral_reasoning or is_nemotron) else 200,  # 110 cut off verbose JSON
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    if is_mistral_reasoning:
        payload["reasoning_effort"] = "low"
    if is_nemotron:
        payload["reasoning_budget"] = 128
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "MacroTradingBot/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=req_timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    msg = data["choices"][0]["message"]
    out = str(msg.get("content") or "").strip()
    if "{" not in out:  # some reasoning models return the JSON only in reasoning_content
        out = str(msg.get("reasoning_content") or msg.get("reasoning") or out).strip()
    return out


def _endpoint_model_key(label: str, model: str, base_url: str) -> str:
    """Map an endpoint tuple to its canonical ai_status model key."""
    if label.startswith("claude:"):
        return f"claude:{model}"
    from urllib.parse import urlparse
    host = urlparse(base_url).netloc or base_url.replace("https://", "").replace("http://", "").split("/")[0]
    return f"{host}:{model}"


def _run_parallel_ensemble(
    prompt: str,
    endpoints: list[tuple[str, str, str, str]],
    timeout: float = 9.0,
) -> tuple[bool, float, float, str, str] | None:
    """Run multiple diverse LLMs across providers (Claude, Freemodel, 100MilionSeek, Experiential, Ant-Ling)
    simultaneously in parallel and compute a majority-vote consensus with confidence scoring.
    Each endpoint tuple is (label, model, api_key, base_url).
    """
    valid = [
        e for e in endpoints
        if e[1] and e[2] and e[3] and ai_status.is_model_healthy_for_routing(_endpoint_model_key(e[0], e[1], e[3]))
    ]
    if not valid:
        return None
    results: list[tuple[str, bool, float, float, str]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(valid))) as pool:
        futs = {}
        for (label, model, key, base) in valid:
            if label.startswith("claude:"):
                futs[pool.submit(_call_anthropic, prompt, model, key, base, timeout)] = label
            else:
                futs[pool.submit(_call_openai_compat, prompt, model, key, base, timeout)] = label
        try:
            for fut in as_completed(futs, timeout=timeout + 0.5):
                lbl = futs[fut]
                try:
                    raw = fut.result()
                    approved, sm, conf, reason = _parse_json_decision_with_confidence(raw)
                    results.append((lbl, approved, sm, conf, reason))
                except Exception:
                    continue
        except Exception:
            pass
    if not results:
        return None
    approvals = [r for r in results if r[1]]
    rejections = [r for r in results if not r[1]]
    avg_conf = round(sum(r[3] for r in results) / len(results), 1)
    approved_final = len(approvals) > len(rejections)
    if approved_final:
        avg_sm = round(sum(r[2] for r in approvals) / len(approvals), 2)
        lead_reason = approvals[0][4]
    else:
        avg_sm = 0.0
        lead_reason = rejections[0][4]
    used_names = "+".join(r[0] for r in results)
    summary = f"[{len(approvals)}/{len(results)} approve | AI Conf {avg_conf:.0f}%] {lead_reason}"
    return approved_final, avg_sm, avg_conf, summary, f"ensemble({used_names})", _inconclusive(results, avg_conf)


def _inconclusive(results: list[tuple[str, bool, float, float, str]], avg_conf: float) -> str:
    """Why the free models could not settle the question ('' when their answer is clear).
    Only then is Claude asked: it is the paid fallback, not a routine voter."""
    n_ok = sum(1 for r in results if r[1])
    n_no = len(results) - n_ok
    if len(results) < 2:
        return f"only {len(results)} free model answered"
    if n_ok == n_no:
        return f"free models split {n_ok}-{n_no}"
    if 52.0 <= avg_conf < 68.0:
        return f"free models borderline (avg confidence {avg_conf:.0f}%)"
    return ""


@ai_status.tracked('groq', 1)
def _call_groq(prompt: str, model: str, api_key: str, timeout: float = 3.5) -> str:
    payload = {
        "model": model,
        "temperature": 0.1,
        "max_tokens": 90,
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "MacroTradingBot/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return str(data["choices"][0]["message"]["content"]).strip()


def _parse_json_decision_with_confidence(raw: str) -> tuple[bool, float, float, str]:
    text = raw.strip()
    if "```" in text:
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        obj = json.loads(text[start : end + 1])
        approved = bool(obj.get("approve", True))
        try:
            sm = float(obj.get("size_multiplier", 1.0))
        except (TypeError, ValueError):
            sm = 1.0
        raw_conf = obj.get("confidence_pct", obj.get("confidence"))
        if raw_conf is None:
            conf = 75.0 if approved else 35.0
        else:
            try:
                conf = float(raw_conf)
            except (TypeError, ValueError):
                conf = 75.0 if approved else 35.0
            if 0.0 < conf <= 1.0:
                conf *= 100.0
        conf = round(max(0.0, min(100.0, conf)), 1)
        sm = round(max(0.5, min(1.25, sm)), 2) if approved else 0.0
        return approved, sm, conf, str(obj.get("reason") or "AI reviewed setup")
    low = text.lower()
    if '"approve": false' in low or "reject" in low or "veto" in low or "do not" in low:
        return False, 0.0, 25.0, text[:120]
    return True, 1.0, 70.0, text[:120]


def _parse_json_decision_with_size(raw: str) -> tuple[bool, float, str]:
    approved, sm, _conf, reason = _parse_json_decision_with_confidence(raw)
    return approved, sm, reason


def _parse_json_decision(raw: str) -> tuple[bool, str]:
    approved, _sm, reason = _parse_json_decision_with_size(raw)
    return approved, reason


def _load_recent_lessons(limit: int = 3) -> list[str]:
    try:
        from pathlib import Path

        p = Path(__file__).resolve().parents[3] / "data" / "ai_trade_lessons.json"
        if not p.exists():
            return []
        items = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return []
        return [str(x.get("lesson", "")).strip() for x in items[-limit:] if isinstance(x, dict) and x.get("lesson")]
    except Exception:
        return []


def evaluate_ai_trade_gate(
    *,
    instrument_id: str,
    direction: str,
    setup_name: str,
    regime: str,
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    rr: float,
    conviction: float,
    rsi_14: float = 50.0,
    macd_hist: float = 0.0,
    obi_ratio: float = 1.0,
    cvd_aggression: str = "NEUTRAL",
    htf_1h_trend: str = "NEUTRAL",
    recent_closes: list[float] | None = None,
    kronos_signal: str = "NEUTRAL",
    kronos_move_pct: float = 0.0,
    kronos_confidence: float = 0.0,
    domain_agent_name: str = "",
    pipeline_summary: str = "",
) -> AITradeDecision:
    """Ask Groq AI whether to approve or veto a proposed trade setup."""
    cache_key = f"{instrument_id}:{direction}:{setup_name}"
    cached = _decision_cache.get(cache_key)
    if cached and (time.time() - cached[1]) <= _CACHE_TTL_SEC:
        return cached[0]

    fm_key = os.getenv("FREEMODEL_API_KEY", "").strip()
    fm_base = os.getenv("FREEMODEL_BASE_URL", "https://freemodel.in").strip()
    fm_models = [
        m.strip()
        for m in os.getenv("FREEMODEL_PARALLEL_MODELS", "deepseek-v4-pro-max,gpt-5.6-terra,grok-4.6").split(",")
        if m.strip()
    ]
    hms_key = os.getenv("HMS_API_KEY", "").strip()
    hms_base = os.getenv("HMS_BASE_URL", "https://100milionseek.top").strip()
    hms_model = os.getenv("HMS_MODEL", "deepseek-v4.1-flash-free").strip()
    exp_key = os.getenv("EXPLABS_API_KEY", "").strip()
    exp_base = os.getenv("EXPLABS_BASE_URL", "https://api.experientiallabs.ai").strip()
    exp_model = os.getenv("EXPLABS_MODEL", "gpt-6-luna").strip()
    ant_key = os.getenv("ANTLING_API_KEY", "").strip()
    ant_base = os.getenv("ANTLING_BASE_URL", "https://api.ant-ling.com").strip()
    ant_model = os.getenv("ANTLING_MODEL", "Ling-3.2-flash").strip()
    nv_key = os.getenv("NVIDIA_API_KEY", "").strip()
    nv_base = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com").strip()
    nv_model = os.getenv("NVIDIA_MODEL", "mistralai/mistral-large-4-1t-a52b").strip()
    nv_glm_key = (os.getenv("NVIDIA_GLM_API_KEY", "") or nv_key).strip()
    nv_glm_model = os.getenv("NVIDIA_GLM_MODEL", "z-ai/glm-5.3-flash").strip()
    nv_nem_key = (os.getenv("NVIDIA_NEMOTRON_API_KEY", "") or nv_key).strip()
    nv_nem_model = os.getenv("NVIDIA_NEMOTRON_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning").strip()

    anthropic_key = (os.getenv("ANTHROPIC_AUTH_TOKEN", "") or os.getenv("ANTHROPIC_API_KEY", "")).strip()
    anthropic_base = os.getenv("ANTHROPIC_BASE_URL", "https://api.fableaiapi.com").strip()
    anthropic_primary = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip()
    anthropic_fallback = os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5").strip()

    parallel_endpoints: list[tuple[str, str, str, str]] = [
        (m, m, fm_key, fm_base) for m in fm_models if fm_key
    ]
    if hms_key and hms_model:
        parallel_endpoints.append((f"hms:{hms_model}", hms_model, hms_key, hms_base))
    if exp_key and exp_model:
        parallel_endpoints.append((f"explabs:{exp_model}", exp_model, exp_key, exp_base))
    if ant_key and ant_model:
        parallel_endpoints.append((f"antling:{ant_model}", ant_model, ant_key, ant_base))
    if nv_key and nv_model:
        parallel_endpoints.append((f"nvidia:{nv_model}", nv_model, nv_key, nv_base))
    if nv_glm_key and nv_glm_model:
        parallel_endpoints.append((f"nvidia:{nv_glm_model}", nv_glm_model, nv_glm_key, nv_base))
    if nv_nem_key and nv_nem_model:
        parallel_endpoints.append((f"nvidia:{nv_nem_model}", nv_nem_model, nv_nem_key, nv_base))

    pkt_base = os.getenv("PACKET_BASE_URL", "https://api.packet.ai").strip()
    for lbl_p, k_env, m_env, m_def in (
        ("packet:deepseek-v4.1-flash", "PACKET_DEEPSEEK_API_KEY", "PACKET_DEEPSEEK_MODEL", "deepseek-ai-deepseek-v4-1-flash-1017"),
        ("packet:nv-deepseek-v4.1-flash", "PACKET_NV_DEEPSEEK_API_KEY", "PACKET_NV_DEEPSEEK_MODEL", "nvidia-deepseek-v4-1-flash-nvfp4"),
        ("packet:minimax-m3.1-flash", "PACKET_MINIMAX_API_KEY", "PACKET_MINIMAX_MODEL", "minimaxai-minimax-m3-1-flash"),
    ):
        pk = os.getenv(k_env, "").strip()
        pm = os.getenv(m_env, m_def).strip()
        if pk and pm:
            parallel_endpoints.append((lbl_p, pm, pk, pkt_base))

    xk_key = os.getenv("XKIRO_API_KEY", "").strip()
    xk_base = os.getenv("XKIRO_BASE_URL", "https://api.xkiro.com").strip()
    if xk_key:
        for xm in [x.strip() for x in os.getenv("XKIRO_TRADE_MODELS", "qwen/qwen3.8-max:free,cohere/command-a").split(",") if x.strip()]:
            parallel_endpoints.append((f"xkiro:{xm}", xm, xk_key, xk_base))

    # Claude credit saver: Claude never joins the routine ensemble; it is a last-resort fallback only.

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    groq_primary = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    groq_fallback = os.getenv("GROQ_FALLBACK_MODEL", "llama-3.1-8b-instant").strip()

    if not parallel_endpoints and not anthropic_key and not groq_key:
        return AITradeDecision(
            approved=True,
            reason="No LLM API key configured; quant consensus approved",
            model_used="none",
            latency_ms=0.0,
            fallback=True,
        )

    closes_str = ", ".join(f"{c:.4g}" for c in (recent_closes or [])[-6:])
    domain_line = f"Domain Agent: {domain_agent_name} | " if domain_agent_name else ""
    lessons = _load_recent_lessons(3)
    lessons_block = ("Recent Live Lessons: " + " | ".join(lessons) + "\n") if lessons else ""

    # Ingest collective Swarm Blackboard messages from other agents
    swarm_comm_block = ""
    try:
        from trading_platform.agents.agent_bus import agent_blackboard
        bb_ctx = agent_blackboard.get_blackboard_context(instrument_id)
        sig_map = bb_ctx.get("latest_signals", {})
        if sig_map:
            comm_lines = [f"- {ag}: [{d.get('intent')}] {d.get('content')}" for ag, d in sig_map.items()]
            swarm_comm_block = "Inter-Agent Swarm Intelligence:\n" + "\n".join(comm_lines[:4]) + "\n"
    except Exception:
        swarm_comm_block = ""

    pipeline_line = f"Multi-Agent Pipeline: {pipeline_summary}\n" if pipeline_summary else ""
    prompt = (
        f"{domain_line}Instrument: {instrument_id} | Direction: {direction} | Setup: {setup_name}\n"
        f"Regime: {regime} | 1H HTF Trend: {htf_1h_trend} | Conviction: {conviction:.1f}/5.0\n"
        f"{pipeline_line}"
        f"Kronos 30m Forecast: {kronos_signal} ({kronos_move_pct:+.2f}%, conf {kronos_confidence*100:.0f}%)\n"
        f"Entry: {entry_price:.4g} | SL: {stop_loss:.4g} | TP: {take_profit:.4g} | R:R: {rr:.2f}\n"
        f"RSI(14): {rsi_14:.1f} | MACD Hist: {macd_hist:.4f} | OBI: {obi_ratio:.2f} | CVD: {cvd_aggression}\n"
        f"Recent 5m Closes: [{closes_str}]\n"
        f"{swarm_comm_block}"
        f"{lessons_block}"
        'Does this trade setup have good confidence (>= 60%) to open right now? Reply ONLY with JSON {"approve": bool, "confidence_pct": float, "size_multiplier": float, "reason": str}.'
    )

    t0 = time.perf_counter()

    # 1. Primary Gate: Parallel Multi-Provider Ensemble (freemodel.in + 100milionseek.top + Experiential + Ant-Ling + Claude)
    if parallel_endpoints:
        ens = _run_parallel_ensemble(prompt, parallel_endpoints, timeout=9.0)
        if ens is not None:
            approved, size_mult, conf_pct, reason, model_label, *_rest = ens
            unclear = str(_rest[0]) if _rest else ""
            if unclear and anthropic_key:
                esc = _claude_gate_decision(
                    prompt + f"\nFree-model panel was inconclusive ({unclear}): {reason}",
                    anthropic_key, anthropic_base, (anthropic_primary, anthropic_fallback), t0, unclear,
                )
                if esc is not None:
                    _decision_cache[cache_key] = (esc, time.time())
                    return esc
            if approved and conf_pct < 60.0:
                approved = False
                size_mult = 0.0
                reason = f"Low AI confidence ({conf_pct:.0f}% < 60%): {reason}"
            dec = AITradeDecision(
                approved=approved,
                reason=reason,
                model_used=model_label,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                fallback=False,
                size_multiplier=size_mult,
                confidence_pct=conf_pct,
            )
            _decision_cache[cache_key] = (dec, time.time())
            return dec

    # 2. Fallback Gate: Groq (free) LLM
    if groq_key:
        for model in (groq_primary, groq_fallback):
            if not model or not ai_status.is_model_healthy_for_routing(f"groq:{model}"):
                continue
            try:
                raw = _call_groq(prompt, model=model, api_key=groq_key, timeout=3.5)
                approved, size_mult, conf_pct, reason = _parse_json_decision_with_confidence(raw)
                if approved and conf_pct < 60.0:
                    approved = False
                    size_mult = 0.0
                    reason = f"Low AI confidence ({conf_pct:.0f}% < 60%): {reason}"
                dec = AITradeDecision(
                    approved=approved,
                    reason=reason,
                    model_used=f"groq:{model}",
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                    fallback=False,
                    size_multiplier=size_mult,
                    confidence_pct=conf_pct,
                )
                _decision_cache[cache_key] = (dec, time.time())
                return dec
            except Exception:
                continue

    # 3. Last-resort Gate: Claude via Anthropic / Fable AI (every free model failed)
    if anthropic_key:
        for model in (anthropic_primary, anthropic_fallback):
            if not model or not ai_status.is_model_healthy_for_routing(f"claude:{model}", cooloff_sec=180.0):
                continue
            try:
                raw = _call_anthropic(prompt, model=model, api_key=anthropic_key, base_url=anthropic_base, timeout=5.0)
                approved, size_mult, conf_pct, reason = _parse_json_decision_with_confidence(raw)
                if approved and conf_pct < 60.0:
                    approved = False
                    size_mult = 0.0
                    reason = f"Low AI confidence ({conf_pct:.0f}% < 60%): {reason}"
                dec = AITradeDecision(
                    approved=approved,
                    reason=reason,
                    model_used=f"claude:{model}",
                    latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
                    fallback=False,
                    size_multiplier=size_mult,
                    confidence_pct=conf_pct,
                )
                _decision_cache[cache_key] = (dec, time.time())
                return dec
            except Exception:
                continue

    return AITradeDecision(
        approved=True,
        reason="AI gate timeout/unavailable; proceeding with quant consensus",
        model_used="fallback",
        latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        fallback=True,
    )


_debate_cache: dict[str, tuple[dict[str, Any], float]] = {}
_DEBATE_CACHE_TTL_SEC = 90.0


def evaluate_claude_research_debate(
    *,
    instrument_id: str,
    direction: str,
    setup_name: str,
    bull_thesis: str,
    bear_thesis: str,
    kronos_signal: str = "NEUTRAL",
    kronos_move_pct: float = 0.0,
    htf_1h_trend: str = "NEUTRAL",
    rsi_14: float = 50.0,
    allow_claude: bool = False,
) -> dict[str, Any]:
    """Run an adversarial Bull vs. Bear Research Judge using free ensemble/Groq models (Claude only when allow_claude=True).

    Cached for 90s per (instrument_id, direction, setup_name) to protect latency and API usage.
    """
    cache_key = f"{instrument_id}:{direction}:{setup_name}"
    cached = _debate_cache.get(cache_key)
    if cached and (time.time() - cached[1]) <= _DEBATE_CACHE_TTL_SEC:
        return cached[0]

    fm_key = os.getenv("FREEMODEL_API_KEY", "").strip()
    fm_base = os.getenv("FREEMODEL_BASE_URL", "https://freemodel.in").strip()
    fm_models = [
        m.strip()
        for m in os.getenv("FREEMODEL_PARALLEL_MODELS", "deepseek-v4-pro-max,gpt-5.6-terra,grok-4.6").split(",")
        if m.strip()
    ][:2]
    hms_key = os.getenv("HMS_API_KEY", "").strip()
    hms_base = os.getenv("HMS_BASE_URL", "https://100milionseek.top").strip()
    hms_model = os.getenv("HMS_MODEL", "deepseek-v4.1-flash-free").strip()
    exp_key = os.getenv("EXPLABS_API_KEY", "").strip()
    exp_base = os.getenv("EXPLABS_BASE_URL", "https://api.experientiallabs.ai").strip()
    exp_model = os.getenv("EXPLABS_MODEL", "gpt-6-luna").strip()
    ant_key = os.getenv("ANTLING_API_KEY", "").strip()
    ant_base = os.getenv("ANTLING_BASE_URL", "https://api.ant-ling.com").strip()
    ant_model = os.getenv("ANTLING_MODEL", "Ling-3.2-flash").strip()

    anthropic_key = (os.getenv("ANTHROPIC_AUTH_TOKEN", "") or os.getenv("ANTHROPIC_API_KEY", "")).strip()
    anthropic_base = os.getenv("ANTHROPIC_BASE_URL", "https://api.fableaiapi.com").strip()
    anthropic_fast = os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5").strip()
    anthropic_main = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    groq_model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
    groq_fallback = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b").strip()

    parallel_endpoints: list[tuple[str, str, str, str]] = [
        (m, m, fm_key, fm_base) for m in fm_models if fm_key
    ]
    if hms_key and hms_model:
        parallel_endpoints.append((f"hms:{hms_model}", hms_model, hms_key, hms_base))
    if exp_key and exp_model:
        parallel_endpoints.append((f"explabs:{exp_model}", exp_model, exp_key, exp_base))
    if ant_key and ant_model:
        parallel_endpoints.append((f"antling:{ant_model}", ant_model, ant_key, ant_base))

    nv_nem_key = (os.getenv("NVIDIA_NEMOTRON_API_KEY", "") or os.getenv("NVIDIA_API_KEY", "")).strip()
    nv_nem_base = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com").strip()
    nv_nem_model = os.getenv("NVIDIA_NEMOTRON_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning").strip()
    if nv_nem_key and nv_nem_model:
        parallel_endpoints.append((f"nvidia:{nv_nem_model}", nv_nem_model, nv_nem_key, nv_nem_base))

    pkt_base = os.getenv("PACKET_BASE_URL", "https://api.packet.ai").strip()
    for lbl_p, k_env, m_env, m_def in (
        ("packet:deepseek-v4.1-flash", "PACKET_DEEPSEEK_API_KEY", "PACKET_DEEPSEEK_MODEL", "deepseek-ai-deepseek-v4-1-flash-1017"),
        ("packet:nv-deepseek-v4.1-flash", "PACKET_NV_DEEPSEEK_API_KEY", "PACKET_NV_DEEPSEEK_MODEL", "nvidia-deepseek-v4-1-flash-nvfp4"),
        ("packet:minimax-m3.1-flash", "PACKET_MINIMAX_API_KEY", "PACKET_MINIMAX_MODEL", "minimaxai-minimax-m3-1-flash"),
    ):
        pk = os.getenv(k_env, "").strip()
        pm = os.getenv(m_env, m_def).strip()
        if pk and pm:
            parallel_endpoints.append((lbl_p, pm, pk, pkt_base))

    xk_key = os.getenv("XKIRO_API_KEY", "").strip()
    xk_base = os.getenv("XKIRO_BASE_URL", "https://api.xkiro.com").strip()
    if xk_key:
        for xm in [x.strip() for x in os.getenv("XKIRO_TRADE_MODELS", "qwen/qwen3.8-max:free,cohere/command-a").split(",") if x.strip()]:
            parallel_endpoints.append((f"xkiro:{xm}", xm, xk_key, xk_base))

    # Claude credit saver: Claude never joins the routine debate ensemble.

    if not parallel_endpoints and not (allow_claude and anthropic_key) and not groq_key:
        return {"active": False, "veto": False, "reason": "No LLM key configured", "model_used": "none"}

    # Ingest collective Swarm Blackboard messages from other agents
    swarm_comm_block = ""
    try:
        from trading_platform.agents.agent_bus import agent_blackboard
        bb_ctx = agent_blackboard.get_blackboard_context(instrument_id)
        sig_map = bb_ctx.get("latest_signals", {})
        if sig_map:
            comm_lines = [f"- {ag}: [{d.get('intent')}] {d.get('content')}" for ag, d in sig_map.items()]
            swarm_comm_block = "Swarm Blackboard Context:\n" + "\n".join(comm_lines[:3]) + "\n"
    except Exception:
        swarm_comm_block = ""

    prompt = (
        f"Adversarial Research Debate for {instrument_id} ({direction} via {setup_name}):\n"
        f"Bull Case: {bull_thesis}\n"
        f"Bear Case: {bear_thesis}\n"
        f"Context: 1H HTF={htf_1h_trend}, RSI(14)={rsi_14:.1f}, Kronos 30m={kronos_signal} ({kronos_move_pct:+.2f}%)\n"
        f"{swarm_comm_block}"
        "Act as the Research Judge. Does the proposed direction survive the opposing critique? "
        'Reply ONLY with JSON: {"approve": bool, "reason": "concise 1-sentence judge verdict"}.'
    )

    t0 = time.perf_counter()
    if parallel_endpoints:
        ens = _run_parallel_ensemble(prompt, parallel_endpoints, timeout=9.0)
        if ens is not None:
            approved, _sm, _conf, reason, model_label, *_rest = ens
            unclear = str(_rest[0]) if _rest else ""
            if unclear and allow_claude and anthropic_key:
                for model in (anthropic_main, anthropic_fast):
                    if not model or not ai_status.is_model_healthy_for_routing(f"claude:{model}", cooloff_sec=180.0):
                        continue
                    try:
                        raw = _call_anthropic(prompt + f"\nFree-model panel was inconclusive ({unclear}): {reason}",
                                              model, anthropic_key, anthropic_base, 8.0, purpose="debate_escalation")
                        c_ok, c_reason = _parse_json_decision(raw)
                        res = {"active": True, "veto": not c_ok, "reason": f"[Claude tie-break: {unclear}] {c_reason}",
                               "model_used": f"claude:{model}", "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1)}
                        _debate_cache[cache_key] = (res, time.time())
                        return res
                    except Exception:
                        continue
            res = {
                "active": True,
                "veto": not approved,
                "reason": reason,
                "model_used": model_label,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            }
            _debate_cache[cache_key] = (res, time.time())
            return res

    if groq_key:
        for gm in (groq_model, groq_fallback):
            if not gm or not ai_status.is_model_healthy_for_routing(f"groq:{gm}"):
                continue
            try:
                raw = _call_groq(prompt, model=gm, api_key=groq_key, timeout=3.5)
                approved, reason = _parse_json_decision(raw)
                res = {
                    "active": True,
                    "veto": not approved,
                    "reason": reason,
                    "model_used": f"groq:{gm}",
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                }
                _debate_cache[cache_key] = (res, time.time())
                return res
            except Exception:
                continue

    if allow_claude and anthropic_key:
        for model in (anthropic_main, anthropic_fast):
            if not model or not ai_status.is_model_healthy_for_routing(f"claude:{model}", cooloff_sec=180.0):
                continue
            try:
                raw = _call_anthropic(prompt, model=model, api_key=anthropic_key, base_url=anthropic_base, timeout=4.5)
                approved, reason = _parse_json_decision(raw)
                res = {
                    "active": True,
                    "veto": not approved,
                    "reason": reason,
                    "model_used": f"claude:{model}",
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                }
                _debate_cache[cache_key] = (res, time.time())
                return res
            except Exception:
                continue

    return {"active": False, "veto": False, "reason": "LLM debate timeout", "model_used": "fallback"}


def record_ai_trade_lesson(
    *,
    instrument_id: str,
    direction: str,
    setup_name: str,
    regime: str,
    pnl_usd: float,
    exit_reason: str,
    context: str = "",
) -> str | None:
    """Generate a 1-sentence post-trade autopsy lesson via a free model (never Claude) when a trade closes in loss
    and persist it to data/ai_trade_lessons.json (rolling last 15 lessons) so future pre-trade gates
    avoid repeating recent mistakes.
    """
    if pnl_usd >= 0:
        return None
    prompt = (
        f"Losing trade autopsy: {instrument_id} {direction} via {setup_name} in {regime}, "
        f"PnL=${pnl_usd:+.2f}, exit={exit_reason}. "
        + (f"Measured facts: {context}. Base the lesson on these facts. " if context else "")
        + 'Reply ONLY with JSON: {"approve": false, "reason": "one concrete 12-word lesson to avoid repeating this loss"}.'
    )
    # Free models only: lessons are frequent and low-stakes, so they never spend Claude credits.
    free: list[Callable[[], str]] = []
    gk = os.getenv("GROQ_API_KEY", "").strip()
    gm = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    if gk and gm and ai_status.is_model_healthy_for_routing(f"groq:{gm}"):
        free.append(lambda: _call_groq(prompt, model=gm, api_key=gk, timeout=4.5))
    for kenv, benv, menv, bdef, mdef in (
        ("PACKET_QWEN_API_KEY", "PACKET_BASE_URL", "PACKET_QWEN_MODEL", "https://api.packet.ai", "qwen-qwen2-5-1-5b-instruct"),
        ("ANTLING_API_KEY", "ANTLING_BASE_URL", "ANTLING_MODEL", "https://api.ant-ling.com", "Ling-3.2-flash"),
        ("EXPLABS_API_KEY", "EXPLABS_BASE_URL", "EXPLABS_MODEL", "https://api.experientiallabs.ai", "gpt-6-luna"),
    ):
        k, b, m = os.getenv(kenv, "").strip(), os.getenv(benv, bdef).strip(), os.getenv(menv, mdef).strip()
        if k and m and ai_status.is_model_healthy_for_routing(_endpoint_model_key("x", m, b)):
            free.append(lambda k=k, b=b, m=m: _call_openai_compat(prompt, m, k, b, 7.5))
    raw = ""
    for call in free:
        try:
            raw = call()
            if raw:
                break
        except Exception:
            continue
    if not raw:
        return None
    try:
        from pathlib import Path

        _, lesson = _parse_json_decision(raw)
        lesson = lesson.strip()
        if not lesson:
            return None
        p = Path(__file__).resolve().parents[3] / "data" / "ai_trade_lessons.json"
        items: list[dict[str, Any]] = []
        if p.exists():
            try:
                loaded = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    items = loaded
            except Exception:
                items = []
        items.append({
            "instrument_id": instrument_id,
            "setup": setup_name,
            "pnl_usd": round(pnl_usd, 2),
            "facts": context[:300],
            "lesson": f"{instrument_id} ({setup_name}): {lesson}",
        })
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(items[-15:], indent=2), encoding="utf-8")
        return lesson
    except Exception:
        return None



def _claude_gate_decision(
    prompt: str, key: str, base: str, models: tuple[str, ...], t0: float, why: str,
) -> AITradeDecision | None:
    """Ask Claude to settle a gate decision the free models could not. None if Claude is unavailable."""
    for model in models:
        if not model or not ai_status.is_model_healthy_for_routing(f"claude:{model}", cooloff_sec=180.0):
            continue
        try:
            raw = _call_anthropic(prompt, model, key, base, 8.0, purpose="gate_escalation")
            approved, size_mult, conf_pct, reason = _parse_json_decision_with_confidence(raw)
            if approved and conf_pct < 60.0:
                approved, size_mult = False, 0.0
                reason = f"Low AI confidence ({conf_pct:.0f}% < 60%): {reason}"
            return AITradeDecision(
                approved=approved, reason=f"[Claude tie-break: {why}] {reason}", model_used=f"claude:{model}",
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 1), fallback=False,
                size_multiplier=size_mult, confidence_pct=conf_pct,
            )
        except Exception:
            continue
    return None
