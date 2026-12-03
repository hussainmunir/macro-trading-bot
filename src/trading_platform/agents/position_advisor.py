"""AI position advisor: Claude (primary) and Groq (fallback) review an open trade and may order the bot to act.

The model never touches the book directly. It returns one of three actions and `validate_decision` enforces
hard safety rules before the server applies anything:

* HOLD       - leave the trade alone.
* CLOSE      - exit at market now (needs confidence >= MIN_CLOSE_CONFIDENCE).
* SET_STOP   - move the stop. It may only TIGHTEN (toward/into profit, or closer in a losing trade), never
               widen risk, and must stay a minimum distance away from the live price so it cannot instantly trigger.
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from dataclasses import dataclass
from typing import Any

from urllib.parse import urlparse

from trading_platform.agents import ai_model_policy, ai_status, claude_budget

try:
    from dotenv import load_dotenv

    load_dotenv(".env")
except Exception:  # pragma: no cover
    pass

MIN_CLOSE_CONFIDENCE = 0.70
MIN_STOP_CONFIDENCE = 0.50
MIN_STOP_GAP_PCT = 0.0005  # stop must sit at least 0.05% away from the live price

SYSTEM_PROMPT = (
    "You are a veteran trade manager supervising ONE open paper-trading position with live market data. "
    "You are given the position, its stop and target, R-multiple P&L, the Kronos 30m forecast, trend, momentum, "
    "orderflow and recent candles. Decide the best action right now:\n"
    "- HOLD: thesis intact, nothing to change.\n"
    "- SET_STOP: tighten the stop. In profit, trail it to lock gains behind structure. In a loss, you may only move the "
    "stop CLOSER to price (never farther), e.g. when the thesis is weakening but not yet invalid.\n"
    "- CLOSE: exit now because the thesis is broken or the market has turned against the position.\n"
    "Rules: trust the stated live price and stop distance over any other number; never widen a stop; do not close a healthy trade just because it is slightly red; prefer HOLD when unsure. "
    'Reply ONLY with JSON: {"action":"HOLD|SET_STOP|CLOSE","new_stop":number or null,"confidence":0..1,"reason":"one sentence"}'
)


@dataclass
class Decision:
    action: str
    new_stop: float | None
    confidence: float
    reason: str
    model: str = ""
    latency_ms: float = 0.0


def _post(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


@claude_budget.metered
@ai_status.tracked('claude', 1, 3)
def _claude(prompt: str, model: str, key: str, base: str, timeout: float) -> str:
    data = _claude_post(prompt, model, key, base, timeout)
    claude_budget.note_usage(claude_budget.current_purpose(), data.get("usage"))
    return str("".join(str(b.get("text", "")) for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")).strip()


def _claude_post(prompt: str, model: str, key: str, base: str, timeout: float) -> dict[str, Any]:
    return _post(
        base.rstrip("/") + "/v1/messages",
        {"model": model, "max_tokens": 260, "temperature": 0.1, "system": SYSTEM_PROMPT,
         "messages": [{"role": "user", "content": prompt}]},
        {"Authorization": f"Bearer {key}", "x-api-key": key, "anthropic-version": "2023-06-01",
         "content-type": "application/json", "User-Agent": "MacroTradingBot/1.0"},
        timeout,
    )


@ai_status.tracked('groq', 1)
def _groq(prompt: str, model: str, key: str, timeout: float) -> str:
    data = _post(
        "https://api.groq.com/openai/v1/chat/completions",
        {"model": model, "temperature": 0.1, "max_tokens": 260,
         "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]},
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "MacroTradingBot/1.0"},
        timeout,
    )
    return str(data["choices"][0]["message"]["content"]).strip()


def parse_decision(raw: str) -> Decision:
    text = raw.strip()
    a, b = text.find("{"), text.rfind("}")
    if a == -1 or b <= a:
        raise ValueError("no JSON in model reply")
    obj = json.loads(text[a : b + 1])
    action = str(obj.get("action", "HOLD")).upper().strip()
    if action not in ("HOLD", "CLOSE", "SET_STOP"):
        action = "HOLD"
    ns = obj.get("new_stop")
    try:
        ns = float(ns) if ns is not None else None
    except (TypeError, ValueError):
        ns = None
    try:
        conf = max(0.0, min(1.0, float(obj.get("confidence", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    return Decision(action, ns, conf, str(obj.get("reason") or "")[:300])


def openai_compat_endpoints() -> list[tuple[str, str, str, str]]:
    """Configured free OpenAI-compatible endpoints as (label, model, key, base_url), preferred first."""
    endpoints: list[tuple[str, str, str, str]] = []
    nv_key = (os.getenv("NVIDIA_NEMOTRON_API_KEY", "") or os.getenv("NVIDIA_API_KEY", "")).strip()
    nv_base = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com").strip()
    nv_nem = os.getenv("NVIDIA_NEMOTRON_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning").strip()
    if nv_key and nv_nem:
        endpoints.append((f"nvidia:{nv_nem}", nv_nem, nv_key, nv_base))

    exp_key = os.getenv("EXPLABS_API_KEY", "").strip()
    exp_base = os.getenv("EXPLABS_BASE_URL", "https://api.experientiallabs.ai").strip()
    exp_model = os.getenv("EXPLABS_MODEL", "gpt-6-luna").strip()
    if exp_key and exp_model:
        endpoints.append((f"explabs:{exp_model}", exp_model, exp_key, exp_base))

    ant_key = os.getenv("ANTLING_API_KEY", "").strip()
    ant_base = os.getenv("ANTLING_BASE_URL", "https://api.ant-ling.com").strip()
    ant_model = os.getenv("ANTLING_MODEL", "Ling-3.2-flash").strip()
    if ant_key and ant_model:
        endpoints.append((f"antling:{ant_model}", ant_model, ant_key, ant_base))

    pkt_base = os.getenv("PACKET_BASE_URL", "https://api.packet.ai").strip()
    for lbl_p, k_env, m_env, m_def in (
        ("packet:deepseek-v4.1-flash", "PACKET_DEEPSEEK_API_KEY", "PACKET_DEEPSEEK_MODEL", "deepseek-ai-deepseek-v4-1-flash-1017"),
        ("packet:minimax-m3.1-flash", "PACKET_MINIMAX_API_KEY", "PACKET_MINIMAX_MODEL", "minimaxai-minimax-m3-1-flash"),
        ("packet:nv-deepseek-v4.1-flash", "PACKET_NV_DEEPSEEK_API_KEY", "PACKET_NV_DEEPSEEK_MODEL", "nvidia-deepseek-v4-1-flash-nvfp4"),
    ):
        pk = os.getenv(k_env, "").strip()
        pm = os.getenv(m_env, m_def).strip()
        if pk and pm:
            endpoints.append((lbl_p, pm, pk, pkt_base))

    xk_key = os.getenv("XKIRO_API_KEY", "").strip()
    xk_base = os.getenv("XKIRO_BASE_URL", "https://api.xkiro.com").strip()
    if xk_key:
        for xm in [x.strip() for x in os.getenv("XKIRO_TRADE_MODELS", "qwen/qwen3.8-max:free,cohere/command-a").split(",") if x.strip()]:
            endpoints.append((f"xkiro:{xm}", xm, xk_key, xk_base))

    hms_key = os.getenv("HMS_API_KEY", "").strip()
    hms_base = os.getenv("HMS_BASE_URL", "https://100milionseek.top").strip()
    if hms_key:
        hms_model = os.getenv("HMS_MODEL", "deepseek-v4.1-flash-free").strip()
        endpoints.append((f"hms:{hms_model}", hms_model, hms_key, hms_base))

    fm_key = os.getenv("FREEMODEL_API_KEY", "").strip()
    fm_base = os.getenv("FREEMODEL_BASE_URL", "https://freemodel.in").strip()
    if fm_key:
        for m in ("deepseek-v4-pro-max", "gpt-5.6-terra", "grok-4.6"):
            endpoints.append((m, m, fm_key, fm_base))

    return endpoints


def ask_model(prompt: str, timeout: float = 12.0) -> Decision:
    """Multi-provider call: NVIDIA Nemotron + healthy OpenAI-compat -> Claude -> Groq."""
    t0 = time.perf_counter()
    errors: list[str] = []

    # 1. Primary: Enabled OpenAI-compatible providers (NVIDIA Nemotron first, then Experiential, Ant-Ling, HMS, Freemodel)
    endpoints = openai_compat_endpoints()

    for lbl, m, k, base in endpoints:
        host = urlparse(base).netloc or "openai-compat"
        if not ai_status.is_model_healthy_for_routing(f"{host}:{m}"):
            continue
        is_nem = "nemotron" in m.lower()
        is_nv = "nvidia.com" in base.lower()
        req_timeout = max(timeout, 15.0) if (is_nv or is_nem) else min(8.0, timeout)
        payload: dict[str, Any] = {
            "model": m,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 512,  # 220 truncated the JSON of verbose models (Ling, gpt-6-luna) -> ValueError
        }
        if is_nem:
            payload["reasoning_budget"] = 128
        headers = {
            "Authorization": f"Bearer {k}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "MacroTradingBot/1.0",
        }
        t_call = time.perf_counter()
        try:
            res = _post(base.rstrip("/") + "/v1/chat/completions", payload, headers, timeout=req_timeout)
            msg = res.get("choices", [{}])[0].get("message", {}) or {}
            raw = str(msg.get("content") or "").strip()
            if "{" not in raw:  # reasoning models sometimes put the answer only in reasoning_content
                raw = str(msg.get("reasoning_content") or msg.get("reasoning") or raw).strip()
            d = parse_decision(raw)
            ai_status.record(host, m, True, (time.perf_counter() - t_call) * 1000.0, None, host)
            d.model, d.latency_ms = lbl, round((time.perf_counter() - t0) * 1000, 1)
            return d
        except Exception as e:
            ai_status.record(host, m, False, (time.perf_counter() - t_call) * 1000.0, type(e).__name__, host)
            errors.append(f"{lbl}: {type(e).__name__}")

    # 2. Fallback: Groq (free)
    gkey = os.getenv("GROQ_API_KEY", "").strip()
    if gkey:
        for m in (os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b").strip(), os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()):
            if not m or not ai_status.is_model_healthy_for_routing(f"groq:{m}"):
                continue
            try:
                d = parse_decision(_groq(prompt, m, gkey, timeout))
                d.model, d.latency_ms = f"groq:{m}", round((time.perf_counter() - t0) * 1000, 1)
                return d
            except Exception as e:  # noqa: BLE001
                errors.append(f"groq:{m}: {type(e).__name__}")
    # 3. Last resort: Claude (paid) - only when every free model failed
    key = (os.getenv("ANTHROPIC_AUTH_TOKEN", "") or os.getenv("ANTHROPIC_API_KEY", "")).strip()
    base = os.getenv("ANTHROPIC_BASE_URL", "https://api.fableaiapi.com").strip()
    if key:
        for m in (os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip(), os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5").strip()):
            if not m or not ai_model_policy.is_model_enabled(f"claude:{m}"):
                continue
            try:
                d = parse_decision(_claude(prompt, m, key, base, timeout))
                d.model, d.latency_ms = f"claude:{m}", round((time.perf_counter() - t0) * 1000, 1)
                return d
            except Exception as e:  # noqa: BLE001
                errors.append(f"{m}: {type(e).__name__}")

    raise RuntimeError("no AI model available: " + "; ".join(errors or ["no API keys configured"]))


def build_prompt(p: dict[str, Any]) -> str:
    k = p.get("kronos") or {}
    rc = [c for c in (p.get("recent_closes") or []) if c > 0][-12:]
    if rc and abs(rc[-1] - p["price"]) / p["price"] > 0.02:
        rc = []  # candle cache disagrees with the live price: do not feed the model stale bars
    closes = ", ".join(f"{c:.6g}" for c in rc) if rc else "unavailable (use live price only)"

    # Ingest collective Swarm Blackboard messages from other agents
    swarm_comm_block = ""
    try:
        from trading_platform.agents.agent_bus import agent_blackboard
        bb_ctx = agent_blackboard.get_blackboard_context(p["instrument_id"])
        sig_map = bb_ctx.get("latest_signals", {})
        if sig_map:
            comm_lines = [f"- {ag}: [{d.get('intent')}] {d.get('content')}" for ag, d in sig_map.items()]
            swarm_comm_block = "Swarm Agent Dialogue:\n" + "\n".join(comm_lines[:3]) + "\n"
    except Exception:
        swarm_comm_block = ""

    return (
        f"Instrument: {p['instrument_id']} | {p['direction']} | setup {p.get('setup', '?')} | regime {p.get('regime', '?')}\n"
        f"Entry {p['entry_price']:.6g} | Now {p['price']:.6g} | Stop {p['stop_loss']:.6g} | Target {p['take_profit']:.6g}\n"
        f"P&L {p['unreal_r']:+.2f}R ({p['unreal_pct']:+.2f}%) | Peak {p['mfe_r']:+.2f}R | Held {p['held_min']:.0f} min | "
        f"Initial risk/unit {p['initial_risk']:.6g}\n"
        f"Kronos 30m forecast: {k.get('signal', 'UNAVAILABLE')} ({k.get('expected_move_pct', 0.0):+.2f}%, "
        f"conf {float(k.get('confidence', 0.0)) * 100:.0f}%) - {k.get('insight', '')}\n"
        f"RSI {p.get('rsi', 50):.0f} | MACD hist {p.get('macd_hist', 0):+.4f}\n"
        f"Recent 5m closes (old to new): [{closes}]\n"
        f"{swarm_comm_block}"
        "What should we do with this position now?"
    )


def validate_decision(dec: Decision, *, direction: str, price: float, stop_loss: float, entry_price: float,
                      allow_close: bool = True, held_s: float = 1e9, profit_only_stop: bool = False,
                      min_profit_pct: float = 0.0) -> tuple[str, float | None, str]:
    """Return (action, stop, note). Anything unsafe degrades to HOLD with the reason."""
    is_long = direction == "LONG"
    if dec.action == "CLOSE":
        if not allow_close:
            return "HOLD", None, "close not allowed for this lane"
        if dec.confidence < MIN_CLOSE_CONFIDENCE:
            return "HOLD", None, f"close confidence {dec.confidence:.2f} < {MIN_CLOSE_CONFIDENCE}"
        if held_s < 60:
            return "HOLD", None, "position too new to close on AI review"
        return "CLOSE", None, "ok"
    if dec.action == "SET_STOP":
        ns = dec.new_stop
        if ns is None or ns <= 0:
            return "HOLD", None, "no usable stop level"
        if dec.confidence < MIN_STOP_CONFIDENCE:
            return "HOLD", None, f"stop confidence {dec.confidence:.2f} < {MIN_STOP_CONFIDENCE}"
        if (is_long and ns <= stop_loss) or (not is_long and ns >= stop_loss):
            return "HOLD", None, "refused: stop would not tighten (never widen risk)"
        if profit_only_stop:
            req_long = entry_price * (1.0 + max(0.0, min_profit_pct))
            req_short = entry_price * (1.0 - max(0.0, min_profit_pct))
            if (is_long and ns < req_long) or (not is_long and ns > req_short):
                if min_profit_pct > 0:
                    return "HOLD", None, f"refused: stop does not clear {min_profit_pct * 100:.2f}% round-trip fees+slippage"
                return "HOLD", None, "refused: never strangle stop on the loss side (only lock profit/BE)"
        gap = price * MIN_STOP_GAP_PCT
        if (is_long and ns > price - gap) or (not is_long and ns < price + gap):
            return "HOLD", None, "refused: stop too close to live price"
        return "SET_STOP", ns, "ok"
    return "HOLD", None, "ok"
