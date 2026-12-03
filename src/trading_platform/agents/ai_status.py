"""Passive health tracking and catalog management for every AI model.

Tracks all configured AI models (Claude, Groq, Freemodel, 100MilionSeek, Experiential, Ant-Ling, Kronos).
Allows enabling/disabling models via ai_model_policy.
"""

from __future__ import annotations

import functools
import os
import threading
import time
from collections import deque
from typing import Any, Callable
from urllib.parse import urlparse

from trading_platform.agents import ai_model_policy

_lock = threading.Lock()
_HISTORY = 60  # calls remembered per model
_models: dict[str, dict[str, Any]] = {}


def _entry(key: str, provider: str, model: str, host: str) -> dict[str, Any]:
    return _models.setdefault(key, {
        "key": key, "provider": provider, "model": model, "host": host, "calls": 0, "ok": 0, "fail": 0,
        "consecutive_fail": 0, "last_ok_at": None, "last_fail_at": None, "last_error": None,
        "recent": deque(maxlen=_HISTORY),  # (ts, ok, latency_ms)
    })


def _err_text(exc: BaseException) -> str:
    code = getattr(exc, "code", None)
    name = type(exc).__name__
    return f"{name} {code}" if code else name


def record(provider: str, model: str, ok: bool, latency_ms: float, error: str | None = None, host: str = "") -> None:
    now = time.time()
    with _lock:
        key = f"{provider}:{model}"
        e = _entry(key, provider, model, host)
        e["calls"] += 1
        e["recent"].append((now, ok, latency_ms))
        if ok:
            e["ok"] += 1
            e["consecutive_fail"] = 0
            e["last_ok_at"] = now
        else:
            e["fail"] += 1
            e["consecutive_fail"] += 1
            e["last_fail_at"] = now
            e["last_error"] = (error or "error")[:80]


def tracked(kind: str, model_arg: int = 1, base_arg: int | None = None) -> Callable:
    """Decorator for blocking call helpers. `kind` = provider label; base_arg = positional index of base_url."""

    def deco(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            model = str(kwargs.get("model") or (args[model_arg] if len(args) > model_arg else "?"))
            base = kwargs.get("base_url") or (args[base_arg] if base_arg is not None and len(args) > base_arg else "")
            host = urlparse(str(base)).netloc if base else ""
            provider = kind if kind != "openai_compat" else (host or "openai-compat")
            t0 = time.perf_counter()
            try:
                out = fn(*args, **kwargs)
            except Exception as exc:
                record(provider, model, False, (time.perf_counter() - t0) * 1000.0, _err_text(exc), host)
                raise
            record(provider, model, True, (time.perf_counter() - t0) * 1000.0, None, host)
            return out

        return wrapper

    return deco


DOWN_COOLOFF_SEC = 900.0


def _state(e: dict[str, Any], now: float) -> str:
    if not e["calls"]:
        return "UNTESTED"
    rec = list(e["recent"])
    if e["consecutive_fail"] >= 3:
        return "DOWN"
    fails = sum(1 for _, ok, _ in rec[-10:] if not ok)
    if e["consecutive_fail"] >= 1 or fails >= 3:
        return "DEGRADED"
    if e["last_ok_at"] and now - e["last_ok_at"] > 6 * 3600:
        return "IDLE"
    return "AVAILABLE"


def is_model_healthy_for_routing(key: str, cooloff_sec: float = DOWN_COOLOFF_SEC) -> bool:
    """Return False when a model is disabled or in DOWN circuit-breaker cool-off."""
    if not ai_model_policy.is_model_enabled(key):
        return False
    now = time.time()
    with _lock:
        e = _models.get(key)
        if e is None:
            return True
        if e["consecutive_fail"] >= 3 and e["last_fail_at"] and (now - float(e["last_fail_at"])) < cooloff_sec:
            return False
    return True


def _pct(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    vals = sorted(vals)
    return round(vals[min(len(vals) - 1, int(q * len(vals)))], 1)


def get_all_catalog_models() -> list[tuple[str, str, str, str]]:
    """Return all known configured models as (key, provider, model, host)."""
    items: list[tuple[str, str, str, str]] = []

    # Claude
    ck = (os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("ANTHROPIC_API_KEY") or "").strip()
    cbase = os.getenv("ANTHROPIC_BASE_URL", "https://api.fableaiapi.com").strip()
    chost = urlparse(cbase).netloc or "api.fableaiapi.com"
    if ck:
        for m in (os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip(), os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5").strip()):
            if m:
                items.append((f"claude:{m}", "claude", m, chost))

    # Experiential Labs
    exp_k = os.getenv("EXPLABS_API_KEY", "").strip()
    exp_b = os.getenv("EXPLABS_BASE_URL", "https://api.experientiallabs.ai").strip()
    exp_host = urlparse(exp_b).netloc or "api.experientiallabs.ai"
    exp_m = os.getenv("EXPLABS_MODEL", "gpt-6-luna").strip()
    if exp_k and exp_m:
        items.append((f"{exp_host}:{exp_m}", exp_host, exp_m, exp_host))

    # Ant-Ling Studio
    ant_k = os.getenv("ANTLING_API_KEY", "").strip()
    ant_b = os.getenv("ANTLING_BASE_URL", "https://api.ant-ling.com").strip()
    ant_host = urlparse(ant_b).netloc or "api.ant-ling.com"
    ant_m = os.getenv("ANTLING_MODEL", "Ling-3.2-flash").strip()
    if ant_k and ant_m:
        items.append((f"{ant_host}:{ant_m}", ant_host, ant_m, ant_host))

    # Packet.ai
    pkt_b = os.getenv("PACKET_BASE_URL", "https://api.packet.ai").strip()
    pkt_host = urlparse(pkt_b).netloc or "api.packet.ai"
    for k_env, m_env, m_def in (
        ("PACKET_DEEPSEEK_API_KEY", "PACKET_DEEPSEEK_MODEL", "deepseek-ai-deepseek-v4-1-flash-1017"),
        ("PACKET_NV_DEEPSEEK_API_KEY", "PACKET_NV_DEEPSEEK_MODEL", "nvidia-deepseek-v4-1-flash-nvfp4"),
        ("PACKET_MINIMAX_API_KEY", "PACKET_MINIMAX_MODEL", "minimaxai-minimax-m3-1-flash"),
        ("PACKET_QWEN_API_KEY", "PACKET_QWEN_MODEL", "qwen-qwen2-5-1-5b-instruct"),
    ):
        pk = os.getenv(k_env, "").strip()
        pm = os.getenv(m_env, m_def).strip()
        if pk and pm:
            items.append((f"{pkt_host}:{pm}", pkt_host, pm, pkt_host))

    # XKiro
    xk_k = os.getenv("XKIRO_API_KEY", "").strip()
    xk_b = os.getenv("XKIRO_BASE_URL", "https://api.xkiro.com").strip()
    xk_host = urlparse(xk_b).netloc or "api.xkiro.com"
    if xk_k:
        for m in [x.strip() for x in os.getenv("XKIRO_TRADE_MODELS", "qwen/qwen3.8-max:free,cohere/command-a").split(",") if x.strip()]:
            items.append((f"{xk_host}:{m}", xk_host, m, xk_host))
        xk_v = os.getenv("XKIRO_VISION_MODEL", "qwen/qwen3-vl-plus:free").strip()
        if xk_v:
            items.append((f"{xk_host}:{xk_v}", xk_host, xk_v, xk_host))

    # NVIDIA NIM
    nv_k = os.getenv("NVIDIA_API_KEY", "").strip()
    nv_b = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com").strip()
    nv_host = urlparse(nv_b).netloc or "integrate.api.nvidia.com"
    nv_m = os.getenv("NVIDIA_MODEL", "mistralai/mistral-large-4-1t-a52b").strip()
    if nv_k and nv_m:
        items.append((f"{nv_host}:{nv_m}", nv_host, nv_m, nv_host))
    nv_glm_k = (os.getenv("NVIDIA_GLM_API_KEY", "") or nv_k).strip()
    nv_glm_m = os.getenv("NVIDIA_GLM_MODEL", "z-ai/glm-5.3-flash").strip()
    if nv_glm_k and nv_glm_m:
        items.append((f"{nv_host}:{nv_glm_m}", nv_host, nv_glm_m, nv_host))
    nv_nem_k = (os.getenv("NVIDIA_NEMOTRON_API_KEY", "") or nv_k).strip()
    nv_nem_m = os.getenv("NVIDIA_NEMOTRON_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning").strip()
    if nv_nem_k and nv_nem_m:
        items.append((f"{nv_host}:{nv_nem_m}", nv_host, nv_nem_m, nv_host))

    # 100MilionSeek
    hms_k = os.getenv("HMS_API_KEY", "").strip()
    hms_b = os.getenv("HMS_BASE_URL", "https://100milionseek.top").strip()
    hms_host = urlparse(hms_b).netloc or "100milionseek.top"
    hms_m = os.getenv("HMS_MODEL", "deepseek-v4.1-flash-free").strip()
    if hms_k and hms_m:
        items.append((f"{hms_host}:{hms_m}", hms_host, hms_m, hms_host))

    # Freemodel
    fm_k = os.getenv("FREEMODEL_API_KEY", "").strip()
    fm_b = os.getenv("FREEMODEL_BASE_URL", "https://freemodel.in").strip()
    fm_host = urlparse(fm_b).netloc or "freemodel.in"
    if fm_k:
        for m in os.getenv("FREEMODEL_PARALLEL_MODELS", "deepseek-v4-pro-max,gpt-5.6-terra,grok-4.6").split(","):
            m = m.strip()
            if m:
                items.append((f"{fm_host}:{m}", fm_host, m, fm_host))

    # Groq
    gk = os.getenv("GROQ_API_KEY", "").strip()
    if gk:
        for m in (os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip(), os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b").strip()):
            if m:
                items.append((f"groq:{m}", "groq", m, "api.groq.com"))

    # Kronos
    from trading_platform.learning.kronos_service import kronos_label
    items.append((f"kronos:{kronos_label()}", "kronos", kronos_label(), "local"))

    return items


def snapshot() -> list[dict[str, Any]]:
    now = time.time()
    # Ensure all configured models are present in _models map so they show up immediately
    with _lock:
        for key, prov, mod, host in get_all_catalog_models():
            _entry(key, prov, mod, host)

        out = []
        for e in _models.values():
            rec = list(e["recent"])
            lat = [l for _, ok, l in rec if ok]
            enabled = ai_model_policy.is_model_enabled(e["key"])
            out.append({
                "key": e["key"],
                "provider": e["provider"],
                "model": e["model"],
                "host": e["host"],
                "state": "DISABLED" if not enabled else _state(e, now),
                "enabled": enabled,
                "calls": e["calls"],
                "ok": e["ok"],
                "fail": e["fail"],
                "success_rate": round(e["ok"] / e["calls"] * 100, 1) if e["calls"] else None,
                "p50_ms": _pct(lat, 0.5),
                "p95_ms": _pct(lat, 0.95),
                "last_ok_age_s": round(now - e["last_ok_at"]) if e["last_ok_at"] else None,
                "last_fail_age_s": round(now - e["last_fail_at"]) if e["last_fail_at"] else None,
                "last_error": e["last_error"],
                "consecutive_fail": e["consecutive_fail"],
            })
    return sorted(out, key=lambda r: (not r["enabled"], r["provider"], r["model"]))


def configured() -> dict[str, Any]:
    """What is set up (booleans and model names only, never keys)."""
    return {
        "claude": {
            "key_set": bool((os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("ANTHROPIC_API_KEY") or "").strip()),
            "base_url": urlparse(os.getenv("ANTHROPIC_BASE_URL", "")).netloc,
            "models": [m for m in (os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"), os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5")) if m],
        },
        "explabs": {
            "key_set": bool(os.getenv("EXPLABS_API_KEY", "").strip()),
            "models": [os.getenv("EXPLABS_MODEL", "gpt-6-luna").strip()],
        },
        "antling": {
            "key_set": bool(os.getenv("ANTLING_API_KEY", "").strip()),
            "models": [os.getenv("ANTLING_MODEL", "Ling-3.2-flash").strip()],
        },
        "groq": {
            "key_set": bool(os.getenv("GROQ_API_KEY", "").strip()),
            "models": [m for m in (os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"), os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")) if m],
        },
    }


def probe_all(timeout: float = 12.0, include_claude: bool = False) -> list[dict[str, Any]]:
    """Blocking: ping every configured model with a trivial prompt. Claude (paid) only when include_claude."""
    from concurrent.futures import ThreadPoolExecutor
    from trading_platform.agents import position_advisor as pa
    from trading_platform.agents import ai_trade_gate as atg

    jobs: list[Callable[[], Any]] = []

    # Claude
    ck = (os.getenv("ANTHROPIC_AUTH_TOKEN") or os.getenv("ANTHROPIC_API_KEY") or "").strip()
    cbase = os.getenv("ANTHROPIC_BASE_URL", "https://api.fableaiapi.com").strip()
    if ck and include_claude:
        m = os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5").strip()
        if m and ai_model_policy.is_model_enabled(f"claude:{m}"):
            jobs.append(lambda m=m: pa._claude("Reply with the single word: pong", m, ck, cbase, timeout, purpose="manual_probe"))

    # Experiential Labs
    exp_k = os.getenv("EXPLABS_API_KEY", "").strip()
    exp_b = os.getenv("EXPLABS_BASE_URL", "https://api.experientiallabs.ai").strip()
    exp_host = urlparse(exp_b).netloc or "api.experientiallabs.ai"
    exp_m = os.getenv("EXPLABS_MODEL", "gpt-6-luna").strip()
    if exp_k and exp_m and ai_model_policy.is_model_enabled(f"{exp_host}:{exp_m}"):
        jobs.append(lambda: atg._call_openai_compat("Reply with pong", exp_m, exp_k, exp_b, timeout))

    # Ant-Ling
    ant_k = os.getenv("ANTLING_API_KEY", "").strip()
    ant_b = os.getenv("ANTLING_BASE_URL", "https://api.ant-ling.com").strip()
    ant_host = urlparse(ant_b).netloc or "api.ant-ling.com"
    ant_m = os.getenv("ANTLING_MODEL", "Ling-3.2-flash").strip()
    if ant_k and ant_m and ai_model_policy.is_model_enabled(f"{ant_host}:{ant_m}"):
        jobs.append(lambda: atg._call_openai_compat("Reply with pong", ant_m, ant_k, ant_b, timeout))

    # Packet.ai
    pkt_b = os.getenv("PACKET_BASE_URL", "https://api.packet.ai").strip()
    pkt_host = urlparse(pkt_b).netloc or "api.packet.ai"
    for k_env, m_env, m_def in (
        ("PACKET_DEEPSEEK_API_KEY", "PACKET_DEEPSEEK_MODEL", "deepseek-ai-deepseek-v4-1-flash-1017"),
        ("PACKET_NV_DEEPSEEK_API_KEY", "PACKET_NV_DEEPSEEK_MODEL", "nvidia-deepseek-v4-1-flash-nvfp4"),
        ("PACKET_MINIMAX_API_KEY", "PACKET_MINIMAX_MODEL", "minimaxai-minimax-m3-1-flash"),
        ("PACKET_QWEN_API_KEY", "PACKET_QWEN_MODEL", "qwen-qwen2-5-1-5b-instruct"),
    ):
        pk = os.getenv(k_env, "").strip()
        pm = os.getenv(m_env, m_def).strip()
        if pk and pm and ai_model_policy.is_model_enabled(f"{pkt_host}:{pm}"):
            jobs.append(lambda pm=pm, pk=pk: atg._call_openai_compat("Reply with pong", pm, pk, pkt_b, timeout))

    # XKiro
    xk_k = os.getenv("XKIRO_API_KEY", "").strip()
    xk_b = os.getenv("XKIRO_BASE_URL", "https://api.xkiro.com").strip()
    xk_host = urlparse(xk_b).netloc or "api.xkiro.com"
    if xk_k:
        for m in [x.strip() for x in os.getenv("XKIRO_TRADE_MODELS", "qwen/qwen3.8-max:free,cohere/command-a").split(",") if x.strip()]:
            if ai_model_policy.is_model_enabled(f"{xk_host}:{m}"):
                jobs.append(lambda m=m: atg._call_openai_compat("Reply with pong", m, xk_k, xk_b, timeout))
        xk_v = os.getenv("XKIRO_VISION_MODEL", "qwen/qwen3-vl-plus:free").strip()
        if xk_v and ai_model_policy.is_model_enabled(f"{xk_host}:{xk_v}"):
            jobs.append(lambda: atg._call_openai_compat("Reply with pong", xk_v, xk_k, xk_b, timeout))

    # NVIDIA NIM
    nv_k = os.getenv("NVIDIA_API_KEY", "").strip()
    nv_b = os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com").strip()
    nv_host = urlparse(nv_b).netloc or "integrate.api.nvidia.com"
    nv_m = os.getenv("NVIDIA_MODEL", "mistralai/mistral-large-4-1t-a52b").strip()
    if nv_k and nv_m and ai_model_policy.is_model_enabled(f"{nv_host}:{nv_m}"):
        jobs.append(lambda: atg._call_openai_compat("Reply with pong", nv_m, nv_k, nv_b, max(timeout, 15.0)))
    nv_glm_k = (os.getenv("NVIDIA_GLM_API_KEY", "") or nv_k).strip()
    nv_glm_m = os.getenv("NVIDIA_GLM_MODEL", "z-ai/glm-5.3-flash").strip()
    if nv_glm_k and nv_glm_m and ai_model_policy.is_model_enabled(f"{nv_host}:{nv_glm_m}"):
        jobs.append(lambda: atg._call_openai_compat("Reply with pong", nv_glm_m, nv_glm_k, nv_b, max(timeout, 15.0)))
    nv_nem_k = (os.getenv("NVIDIA_NEMOTRON_API_KEY", "") or nv_k).strip()
    nv_nem_m = os.getenv("NVIDIA_NEMOTRON_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning").strip()
    if nv_nem_k and nv_nem_m and ai_model_policy.is_model_enabled(f"{nv_host}:{nv_nem_m}"):
        jobs.append(lambda: atg._call_openai_compat("Reply with pong", nv_nem_m, nv_nem_k, nv_b, max(timeout, 15.0)))

    # 100MilionSeek
    hms_k = os.getenv("HMS_API_KEY", "").strip()
    hms_b = os.getenv("HMS_BASE_URL", "https://100milionseek.top").strip()
    hms_host = urlparse(hms_b).netloc or "100milionseek.top"
    hms_m = os.getenv("HMS_MODEL", "deepseek-v4.1-flash-free").strip()
    if hms_k and hms_m and ai_model_policy.is_model_enabled(f"{hms_host}:{hms_m}"):
        jobs.append(lambda: atg._call_openai_compat("Reply with pong", hms_m, hms_k, hms_b, timeout))

    # Freemodel
    fm_k = os.getenv("FREEMODEL_API_KEY", "").strip()
    fm_b = os.getenv("FREEMODEL_BASE_URL", "https://freemodel.in").strip()
    fm_host = urlparse(fm_b).netloc or "freemodel.in"
    if fm_k:
        for m in os.getenv("FREEMODEL_PARALLEL_MODELS", "deepseek-v4-pro-max,gpt-5.6-terra,grok-4.6").split(","):
            m = m.strip()
            if m and ai_model_policy.is_model_enabled(f"{fm_host}:{m}"):
                jobs.append(lambda m=m: atg._call_openai_compat("Reply with pong", m, fm_k, fm_b, timeout))

    # Groq
    gk = os.getenv("GROQ_API_KEY", "").strip()
    if gk:
        for m in (os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip(), os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b").strip()):
            if m and ai_model_policy.is_model_enabled(f"groq:{m}"):
                jobs.append(lambda m=m: pa._groq("Reply with the single word: pong", m, gk, timeout))

    def run(j: Callable[[], Any]) -> None:
        try:
            j()
        except Exception:
            pass

    with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
        list(pool.map(run, jobs))
    return snapshot()
