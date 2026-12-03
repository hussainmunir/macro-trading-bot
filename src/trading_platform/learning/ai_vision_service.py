"""AI Vision & Visual Language Model (VLM) Autonomous Chart Analysis Service.

Workflow:
1. Captures or renders institutional candlestick charts for major tickers on 5m and 15m timeframes.
2. Overlays technical indicators (EMA 9/21, Bollinger Bands, Volume, RSI) and structural drawings (Support/Resistance, Order Blocks).
3. Evaluates with Kronos Foundation Model on 5m/15m numerical trajectories.
4. Feeds high-resolution chart images into Vision-Language Models (NVIDIA Nemotron-3.5-VL / Claude Vision).
5. Synthesizes a disciplined multi-modal trade decision:
   - Free NVIDIA vision models first; Claude vision only if they all fail (paid fallback).
   - Model stop/target validated (right side of price, sane ATR distance), R:R >= 1.5, Kronos must not disagree.
   - Execution goes through the normal order path (risk engine, kill switch, risk-based sizing).
"""

from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trading_platform.learning.kronos_service import evaluate_kronos_market_signal
from trading_platform.ui.chart_renderer import (
    render_candlestick_chart_png,
    render_mtf_composite_chart_png,
)

logger = logging.getLogger("ai_vision_service")

# Storage directory for captured charts
_CAPTURES_DIR = Path("data/chart_captures")
_CAPTURES_DIR.mkdir(parents=True, exist_ok=True)

# Cache for latest vision evaluations
_vision_cache: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


@dataclass
class VisionAnalysisResult:
    instrument_id: str
    timeframe: str
    signal: str  # BUY | SELL | HOLD
    confidence_pct: float
    reason: str
    key_levels: dict[str, float]
    chart_image_url: str
    kronos_signal: str
    kronos_move_pct: float
    evaluated_at: str
    model_used: str
    latency_ms: float
    meets_threshold: bool


def _load_api_keys() -> dict[str, str]:
    keys = {}
    env_path = Path(".env")
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                keys[k.strip()] = v.strip().strip("\"'")
    # Environment variables take precedence
    for k in ["NVIDIA_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"]:
        if os.getenv(k):
            keys[k] = os.getenv(k, "")
    return keys


def _clean_json_str(s: str) -> str:
    """Fix common minor JSON format errors like unescaped quotes or missing keys."""
    s = s.strip()
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1:
        s = s[start : end + 1]
    return s


_NV_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
_TF_MIN = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240}


def _fmt_p(p: float) -> str:
    return f"{p:,.2f}" if p >= 100 else f"{p:.6g}"


def _parse_vlm_json(content: str) -> dict[str, Any]:
    import re

    raw = _clean_json_str(content)
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    obj: Any = None
    try:
        obj = json.loads(raw)
    except Exception:
        dec = json.JSONDecoder()
        for m in re.finditer(r"\{", raw):
            try:
                cand, _ = dec.raw_decode(raw, m.start())
                if isinstance(cand, dict) and str(cand.get("signal", "")).upper() in ("BUY", "SELL", "HOLD"):
                    obj = cand
                    break
            except Exception:
                continue
        if obj is None:
            fixed = re.sub(r'("reason":\s*)([^"].*?)(\s*,\s*"|\s*})', r'\1"\2"\3', raw)
            obj = json.loads(fixed)
    if not isinstance(obj, dict) or str(obj.get("signal", "")).upper() not in ("BUY", "SELL", "HOLD"):
        raise ValueError("reply has no BUY/SELL/HOLD signal")
    return obj


def _openai_compat_vision(url: str, model: str, prompt: str, image_b64: str, key: str, timeout: float, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_b64}},
        ]}],
        "max_tokens": 1024,
        "temperature": 0.1,
        **(extra or {}),
    }
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "MacroTradingBot-Vision/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    msg = (data.get("choices") or [{}])[0].get("message", {})
    content = (msg.get("content") or "").strip()
    if "{" not in content:  # reasoning models sometimes leave the JSON only in reasoning_content
        content = str(msg.get("reasoning_content") or "")
        content = content[content.rfind("{"):] if "{" in content else ""
    return _parse_vlm_json(content)


def _nvidia_vision(model: str, prompt: str, image_b64: str, key: str, timeout: float, extra: dict[str, Any]) -> dict[str, Any]:
    return _openai_compat_vision(_NV_URL, model, prompt, image_b64, key, timeout, extra)


def _claude_vision(prompt: str, image_b64: str, model: str, key: str, base: str, timeout: float) -> dict[str, Any]:
    """Paid fallback: only reached when every free vision model failed (see claude_budget)."""
    from trading_platform.agents import ai_status, claude_budget

    @claude_budget.metered
    @ai_status.tracked("claude", 1, 3)
    def _call(prompt: str, model: str, key: str, base: str) -> dict[str, Any]:
        media, _, data_b64 = image_b64.partition(";base64,")
        payload = {
            "model": model, "max_tokens": 300, "temperature": 0.1,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media.replace("data:", "") or "image/png", "data": data_b64}},
                {"type": "text", "text": prompt},
            ]}],
        }
        req = urllib.request.Request(
            base.rstrip("/") + "/v1/messages", data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {key}", "x-api-key": key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json", "User-Agent": "MacroTradingBot-Vision/1.0"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        claude_budget.note_usage(claude_budget.current_purpose(), data.get("usage"))
        text = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")
        return _parse_vlm_json(text)

    return _call(prompt, model, key, base, purpose="vision_fallback")


def call_vlm_chart_analysis(
    image_b64: str,
    instrument_id: str,
    timeframe: str,
    current_price: float,
    kronos_summary: str = "",
    indicator_summary: str = "",
    allow_claude: bool = True,
    htf_summary: str = "",
    is_composite: bool = False,
) -> dict[str, Any]:
    """Ask a vision model to read the chart. Free NVIDIA models first; Claude only if they all fail.
    Returns `available=False` (never a fake HOLD verdict) when no model could read the chart."""
    env = _load_api_keys()
    nvidia_key = env.get("NVIDIA_API_KEY") or os.getenv("NVIDIA_API_KEY", "")
    horizon = 6 * _TF_MIN.get(timeframe, 15)
    view_desc = (
        f"TOP panel is 1h macro structure and BOTTOM panel is {timeframe} execution chart"
        if is_composite
        else f"Chart shows {timeframe} candles"
    )
    htf_line = f"\n1h Macro Context: {htf_summary}" if htf_summary else ""
    prompt = (
        f"You are a disciplined institutional technical analyst. Instrument: {instrument_id} ({view_desc}). "
        f"Current price {_fmt_p(current_price)}.\n"
        f"Measured indicators (trust these numbers over visual estimates): {indicator_summary}{htf_line}\n"
        f"Kronos forecast for the next {horizon} minutes: {kronos_summary}.\n"
        "The chart shows candles, EMA 9 (cyan), EMA 21 (amber), EMA 50 (slate), VWAP (dashed gold), "
        "Bollinger Bands 20/2 (purple), Volume, RSI 14, plus Support/Resistance, Volume Profile (POC/VAH/VAL), and Order Blocks.\n"
        "Decide BUY (long), SELL (short) or HOLD. Recommend BUY/SELL ONLY when the 1h macro trend & execution setup align "
        "at a clean structural pullback/breakout-retest — avoid chasing extended moves into S/R or counter-trend chops. "
        "For BUY the stop must be below price and target above; for SELL the reverse (Target >= 1.5x stop distance).\n"
        'Respond ONLY with JSON: {"signal": "BUY"|"SELL"|"HOLD", "confidence_pct": 0-100, '
        '"setup_type": "TrendPullback"|"BreakoutRetest"|"MeanReversion", "reason": "one sentence", '
        '"support_level": number, "resistance_level": number, "target_price": number, "stop_price": number}'
    )
    t0 = time.time()
    errors: list[str] = []
    attempts: list[tuple[str, Any]] = []
    if nvidia_key:
        big = "nvidia/nemotron-3.5-super-vl-120b-a12b"
        nano = os.getenv("NVIDIA_NEMOTRON_MODEL", "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning")
        attempts.append((big, lambda: _nvidia_vision(big, prompt, image_b64, nvidia_key, 45.0, {"chat_template_kwargs": {"enable_thinking": False}})))
        attempts.append((nano, lambda: _nvidia_vision(nano, prompt, image_b64, nvidia_key, 25.0, {})))
    xk_key = os.getenv("XKIRO_API_KEY", "").strip()
    xk_base = os.getenv("XKIRO_BASE_URL", "https://api.xkiro.com").strip().rstrip("/")
    xk_vis = os.getenv("XKIRO_VISION_MODEL", "qwen/qwen3-vl-plus:free").strip()
    if xk_key and xk_vis:
        xk_url = f"{xk_base}/v1/chat/completions"
        attempts.append((f"xkiro:{xk_vis}", lambda: _openai_compat_vision(xk_url, xk_vis, prompt, image_b64, xk_key, 30.0)))
        attempts.append(("xkiro:cohere/command-a-vision", lambda: _openai_compat_vision(xk_url, "cohere/command-a-vision", prompt, image_b64, xk_key, 20.0)))
    for name, fn in attempts:
        for attempt in range(2):
            try:
                out = fn()
                out.update(model_used=name, latency_ms=round((time.time() - t0) * 1000.0, 1), available=True)
                return out
            except urllib.error.HTTPError as e:
                errors.append(f"{name.split('/')[-1]}: HTTP {e.code}")
                if e.code in (429, 502, 503) and attempt == 0:
                    time.sleep(2.0)
                    continue
                break
            except Exception as e:  # noqa: BLE001
                errors.append(f"{name.split('/')[-1]}: {type(e).__name__}")
                break
    # Paid fallback: Claude vision, only because every free model failed.
    ckey = (os.getenv("ANTHROPIC_AUTH_TOKEN", "") or os.getenv("ANTHROPIC_API_KEY", "")).strip()
    if ckey and allow_claude:
        from trading_platform.agents import ai_model_policy

        base = os.getenv("ANTHROPIC_BASE_URL", "https://api.fableaiapi.com").strip()
        for m in (os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip(), os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5").strip()):
            if not m or not ai_model_policy.is_model_enabled(f"claude:{m}"):
                continue
            try:
                out = _claude_vision(prompt, image_b64, m, ckey, base, 30.0)
                out.update(model_used=f"claude:{m}", latency_ms=round((time.time() - t0) * 1000.0, 1), available=True)
                return out
            except Exception as e:  # noqa: BLE001
                errors.append(f"{m}: {type(e).__name__}")
    logger.warning(f"[VLM] no vision model could read {instrument_id} {timeframe}: {'; '.join(errors)}")
    return {
        "signal": "HOLD", "confidence_pct": 0.0, "available": False,
        "reason": "No vision model could read the chart (" + ("; ".join(errors) or "no API key") + ")",
        "model_used": "unavailable", "latency_ms": round((time.time() - t0) * 1000.0, 1),
    }


def _num(x: Any) -> float | None:
    try:
        v = float(x)
        return v if v > 0 and v == v else None
    except (TypeError, ValueError):
        return None


def _atr(highs: list[float], lows: list[float], closes: list[float], n: int = 14) -> float:
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])) for i in range(1, len(closes))]
    trs = trs[-n:]
    return sum(trs) / len(trs) if trs else 0.0


def _ema_last(vals: list[float], n: int) -> float:
    k, e = 2.0 / (n + 1), vals[0]
    for v in vals[1:]:
        e = v * k + e * (1 - k)
    return e


def _rsi_last(closes: list[float], n: int = 14) -> float:
    if len(closes) <= n:
        return 50.0
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0.0)
        losses += max(-d, 0.0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0.0)) / n
        al = (al * (n - 1) + max(-d, 0.0)) / n
    return 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)


def analyze_ticker_chart(
    instrument_id: str,
    timeframe: str = "15m",
    candles: list[dict[str, Any]] | None = None,
    current_price: float = 0.0,
    min_confidence: float = 65.0,
    min_rr: float = 1.5,
    allow_claude: bool = True,
    candles_htf: list[dict[str, Any]] | None = None,
    htf_levels: dict[str, Any] | None = None,
    require_kronos_agreement: bool = False,
) -> VisionAnalysisResult:
    """Render institutional MTF chart (1h + execution), read with VLM, and cross-check with Kronos & hard rules."""
    candles = [c for c in (candles or []) if _num(c.get("close"))]
    warnings: list[str] = []
    if candles and current_price <= 0:
        current_price = float(candles[-1]["close"])
    closes = [float(c["close"]) for c in candles]
    highs = [float(c.get("high", c["close"])) for c in candles]
    lows = [float(c.get("low", c["close"])) for c in candles]

    htf_clean = [c for c in (candles_htf or []) if _num(c.get("close"))]
    htf_bias = "NEUTRAL"
    htf_summary = ""
    if len(htf_clean) >= 25:
        h_closes = [float(c["close"]) for c in htf_clean]
        h_ema9 = _ema_last(h_closes, 9)
        h_ema21 = _ema_last(h_closes, 21)
        h_ema50 = _ema_last(h_closes, 50) if len(h_closes) >= 50 else h_ema21
        h_rsi = _rsi_last(h_closes, 14)
        if h_closes[-1] > h_ema21 and h_ema9 > h_ema21:
            htf_bias = "BULLISH"
        elif h_closes[-1] < h_ema21 and h_ema9 < h_ema21:
            htf_bias = "BEARISH"
        htf_summary = (
            f"1h bias={htf_bias} (close {_fmt_p(h_closes[-1])}, EMA9 {_fmt_p(h_ema9)}, "
            f"EMA21 {_fmt_p(h_ema21)}, EMA50 {_fmt_p(h_ema50)}, RSI14 {h_rsi:.1f})"
        )

    kronos_res: dict[str, Any] = {}
    if len(candles) >= 30:
        try:
            kronos_res = evaluate_kronos_market_signal(instrument_id, candles, current_price, pred_len=6) or {}
        except Exception as k_err:  # noqa: BLE001
            logger.debug(f"[Vision] Kronos error: {k_err}")
    k_sig = str(kronos_res.get("signal", "NEUTRAL")).upper()
    k_move = float(kronos_res.get("expected_move_pct", 0.0) or 0.0)
    k_conf = float(kronos_res.get("confidence", 0.0) or 0.0)
    kronos_summary = f"{k_sig} ({k_move:+.2f}%, confidence {k_conf * 100:.0f}%)" if kronos_res else "unavailable"

    atr = _atr(highs, lows, closes) if len(closes) >= 15 else current_price * 0.005
    res_level = max(highs[-25:]) if highs else current_price * 1.01
    sup_level = min(lows[-25:]) if lows else current_price * 0.99
    ema9_val = _ema_last(closes, 9) if closes else current_price
    ind = ""
    if len(closes) >= 30:
        ind = (f"EMA9 {_fmt_p(ema9_val)}, EMA21 {_fmt_p(_ema_last(closes, 21))}, RSI14 {_rsi_last(closes):.1f}, "
               f"ATR14 {_fmt_p(atr)} ({atr / current_price * 100:.2f}%), 25-bar high {_fmt_p(res_level)}, low {_fmt_p(sup_level)}")

    ltf_drawings: list[dict[str, Any]] = [
        {"type": "resistance", "price": res_level, "label": "Resistance"},
        {"type": "support", "price": sup_level, "label": "Support"},
    ]
    htf_drawings: list[dict[str, Any]] = []
    if isinstance(htf_levels, dict):
        poc_p = _num(htf_levels.get("poc_price"))
        vah_p = _num(htf_levels.get("vah_price"))
        val_p = _num(htf_levels.get("val_price"))
        sup_ob = _num(htf_levels.get("nearest_support_block"))
        res_ob = _num(htf_levels.get("nearest_resistance_block"))
        if poc_p:
            ltf_drawings.append({"type": "poc", "price": poc_p, "label": "POC"})
            htf_drawings.append({"type": "poc", "price": poc_p, "label": "POC"})
        if vah_p:
            ltf_drawings.append({"type": "vah", "price": vah_p, "label": "VAH"})
            htf_drawings.append({"type": "vah", "price": vah_p, "label": "VAH"})
        if val_p:
            ltf_drawings.append({"type": "val", "price": val_p, "label": "VAL"})
            htf_drawings.append({"type": "val", "price": val_p, "label": "VAL"})
        if sup_ob:
            ltf_drawings.append({"type": "order_block", "price": sup_ob, "label": "Bull OB"})
        if res_ob:
            ltf_drawings.append({"type": "order_block", "price": res_ob, "label": "Bear Supply OB"})

    is_composite = len(htf_clean) >= 25
    if is_composite:
        if not htf_drawings:
            h_hi = max(float(c.get("high", c["close"])) for c in htf_clean[-25:])
            h_lo = min(float(c.get("low", c["close"])) for c in htf_clean[-25:])
            htf_drawings = [
                {"type": "resistance", "price": h_hi, "label": "1h Res"},
                {"type": "support", "price": h_lo, "label": "1h Sup"},
            ]
        chart_png = render_mtf_composite_chart_png(
            candles_htf=htf_clean,
            candles_ltf=candles,
            ticker=instrument_id,
            htf_label="1h",
            ltf_label=timeframe,
            width=1100,
            height=760,
            htf_drawings=htf_drawings,
            ltf_drawings=ltf_drawings,
        )
    else:
        chart_png = render_candlestick_chart_png(
            candles=candles, ticker=instrument_id, timeframe=timeframe, width=960, height=540,
            analysis_drawings=ltf_drawings,
        )
    b64_uri = f"data:image/png;base64,{base64.b64encode(chart_png).decode('utf-8')}"
    try:
        (_CAPTURES_DIR / f"{instrument_id}_{timeframe}_{int(time.time())}.png").write_bytes(chart_png)
    except Exception:
        pass

    if len(candles) < 30 or current_price <= 0:
        vlm_res: dict[str, Any] = {"signal": "HOLD", "confidence_pct": 0.0, "available": False, "model_used": "none",
                                   "latency_ms": 0.0, "reason": f"Not enough {timeframe} candles to analyse ({len(candles)})"}
    else:
        vlm_res = call_vlm_chart_analysis(b64_uri, instrument_id, timeframe, current_price, kronos_summary, ind,
                                          allow_claude=allow_claude, htf_summary=htf_summary, is_composite=is_composite)

    sig = str(vlm_res.get("signal", "HOLD")).upper()
    sig = sig if sig in ("BUY", "SELL", "HOLD") else "HOLD"
    try:
        conf = max(0.0, min(100.0, float(vlm_res.get("confidence_pct", 0.0))))
    except (TypeError, ValueError):
        conf = 0.0
    if 0 < conf <= 1.0:
        conf *= 100.0

    # Levels: keep the model's stop/target only if they are on the correct side and sane; else ATR bracket.
    stop, target = _num(vlm_res.get("stop_price")), _num(vlm_res.get("target_price"))
    if sig in ("BUY", "SELL"):
        d = 1 if sig == "BUY" else -1
        ok_stop = stop is not None and d * (current_price - stop) > 0 and 0.4 * atr <= abs(current_price - stop) <= 5 * atr
        ok_tgt = target is not None and d * (target - current_price) > 0
        if not ok_stop:
            warnings.append("model stop invalid -> 1.5 ATR stop")
            stop = current_price - d * 1.5 * atr
        if not ok_tgt:
            warnings.append("model target invalid -> 2.5 ATR target")
            target = current_price + d * 2.5 * atr
    else:
        stop = stop or current_price - 1.5 * atr
        target = target or current_price + 2.5 * atr
    assert stop is not None and target is not None
    rr = abs(target - current_price) / max(1e-12, abs(current_price - stop))

    blockers: list[str] = []
    if not vlm_res.get("available"):
        blockers.append("vision model unavailable")
    if sig == "HOLD":
        blockers.append("model says HOLD")
    if conf < min_confidence:
        blockers.append(f"confidence {conf:.0f}% < {min_confidence:.0f}%")
    if sig in ("BUY", "SELL") and rr < min_rr:
        blockers.append(f"R:R {rr:.2f} < {min_rr}")
    if (sig == "BUY" and k_sig == "BEARISH") or (sig == "SELL" and k_sig == "BULLISH"):
        blockers.append(f"Kronos disagrees ({k_sig})")

    htf_aligned = (sig == "BUY" and htf_bias == "BULLISH") or (sig == "SELL" and htf_bias == "BEARISH")
    if require_kronos_agreement and sig in ("BUY", "SELL"):
        k_agrees = ((sig == "BUY" and k_sig == "BULLISH") or (sig == "SELL" and k_sig == "BEARISH")) and k_conf >= 0.52
        strong_htf_neutral_override = (conf >= 82.0 and htf_aligned and k_sig == "NEUTRAL")
        if not k_agrees and not strong_htf_neutral_override:
            blockers.append(f"Kronos not aligned ({k_sig} {k_conf * 100:.0f}%)")
    meets_threshold = not blockers

    raw_setup_type = str(vlm_res.get("setup_type") or "")
    if raw_setup_type in ("TrendPullback", "BreakoutRetest") or htf_aligned:
        setup_type = "Trend"
    else:
        setup_type = "Reversal"

    res = VisionAnalysisResult(
        instrument_id=instrument_id,
        timeframe=timeframe,
        signal=sig,
        confidence_pct=round(conf, 1),
        reason=str(vlm_res.get("reason", ""))[:300],
        key_levels={
            "support": _num(vlm_res.get("support_level")) or sup_level,
            "resistance": _num(vlm_res.get("resistance_level")) or res_level,
            "target": target,
            "stop": stop,
        },
        chart_image_url=b64_uri,
        kronos_signal=k_sig,
        kronos_move_pct=k_move,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
        model_used=str(vlm_res.get("model_used", "unknown")),
        latency_ms=float(vlm_res.get("latency_ms", 0.0) or 0.0),
        meets_threshold=meets_threshold,
    )
    extra = {
        "rr": round(rr, 2), "blockers": blockers, "warnings": warnings,
        "available": bool(vlm_res.get("available")),
        "kronos_confidence": k_conf, "price_at_analysis": current_price, "atr": atr,
        "ema9": ema9_val, "htf_bias": htf_bias, "setup_type": setup_type, "composite": is_composite,
    }
    with _lock:
        _vision_cache[f"{instrument_id}:{timeframe}"] = {**{k: getattr(res, k) for k in res.__dataclass_fields__}, **extra}
    res.extra = extra  # type: ignore[attr-defined]
    return res


def get_latest_vision_cache() -> dict[str, Any]:
    """Retrieve all cached vision analyses."""
    with _lock:
        return dict(_vision_cache)
