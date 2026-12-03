"""Throttled, CPU-safe wrapper for the Kronos (small or base, see KRONOS_MODEL) financial foundation model.

Safety & Performance Controls:
1. Thread-capping: Restricts PyTorch to max 2 CPU threads so it never starves Windows or the bot's WebSocket event loop.
2. Lazy-loading: Loads weights into memory only on first demand; stays zero-cost when unused.
3. Memory cleanup: Uses torch.no_grad() and lightweight context slices to run within ~250MB RAM.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger("kronos_service")

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_KRONOS_DIR = _REPO_ROOT / "vendor" / "Kronos"

_lock = threading.Lock()
# Kronos' rotary-embedding cache is not thread-safe (it publishes seq_len before the cos/sin tensors), so two
# concurrent predict() calls from the scanner, guardian and AI review made one of them see cos=None and crash with
# "Tensor * NoneType". Inference is therefore serialized.
_infer_lock = threading.Lock()
_predictor_instance: Any = None
_failure_traced = False

# Which Kronos checkpoint to run. KRONOS_MODEL=small|base (env) overrides the default.
#   small: 24.7M params, ~0.5s per forecast on 2 CPU threads
#   base: 102.3M params, ~2.8s per forecast on 2 CPU threads (benchmarked 2026-12-01, i7-1185G7)
# Kronos-large (499M) is not publicly released.
KRONOS_CHECKPOINTS = {"small": "NeoQuasar/Kronos-small", "base": "NeoQuasar/Kronos-base"}
DEFAULT_KRONOS_SIZE = "base"  # 2026-12-01 test, 160 real 5m samples: base 55% dir / corr +0.31, small 49% / -0.04


def kronos_size() -> str:
    import os
    size = os.getenv("KRONOS_MODEL", DEFAULT_KRONOS_SIZE).strip().lower().removeprefix("kronos-")
    return size if size in KRONOS_CHECKPOINTS else DEFAULT_KRONOS_SIZE


def kronos_label() -> str:
    return f"Kronos-{kronos_size()}"


def _record_kronos(ok: bool, ms: float, err: str | None = None) -> None:
    try:
        from trading_platform.agents import ai_status
        ai_status.record('kronos', kronos_label(), ok, ms, err)
    except Exception:
        pass


def _get_predictor():
    global _predictor_instance
    with _lock:
        if _predictor_instance is not None:
            return _predictor_instance

        import sys

        if str(_KRONOS_DIR) not in sys.path:
            sys.path.insert(0, str(_KRONOS_DIR))

        import torch

        # Restrict CPU thread count to 2 threads max to protect PC responsiveness
        torch.set_num_threads(2)

        from model import Kronos, KronosPredictor, KronosTokenizer

        logger.info(f"[Kronos] Initializing {kronos_label()} model and base tokenizer...")
        tokenizer = KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base")
        model = Kronos.from_pretrained(KRONOS_CHECKPOINTS[kronos_size()])
        model.eval()

        # max_context 120 bars is ideal for 5m scalps and fits safely into memory
        _predictor_instance = KronosPredictor(model, tokenizer, max_context=120)
        logger.info(f"[Kronos] {kronos_label()} initialized successfully.")
        return _predictor_instance


def predict_candles_forecast(
    candles: list[dict[str, Any]],
    pred_len: int = 6,
) -> pd.DataFrame | None:
    """Run an autoregressive trajectory prediction on closed candles.

    Args:
        candles: list of OHLCV bar dicts with keys: ['open', 'high', 'low', 'close', 'volume', 'ts' (or 'event_time')]
        pred_len: Number of future bars to project (default 6 bars = 30 mins on 5m candles).

    Returns:
        DataFrame with projected ['open', 'high', 'low', 'close', 'volume'] or None on failure.
    """
    if len(candles) < 30:
        return None

    try:
        import torch

        predictor = _get_predictor()

        records = []
        for c in candles[-120:]:
            payload = {}
            if hasattr(c, "payload") and isinstance(c.payload, dict):
                payload = c.payload
                ts_raw = getattr(c, "event_time", None) or getattr(c, "received_at", None)
            elif hasattr(c, "__dict__"):
                c_data = c.__dict__
                payload = c_data.get("payload") if isinstance(c_data.get("payload"), dict) else c_data
                ts_raw = c_data.get("event_time") or c_data.get("ts") or c_data.get("timestamp") or None
            elif isinstance(c, dict):
                payload = c.get("payload") if isinstance(c.get("payload"), dict) else c
                ts_raw = c.get("event_time") or c.get("ts") or c.get("timestamp") or None
            else:
                c_data = {k: getattr(c, k) for k in dir(c) if not k.startswith("_")}
                payload = c_data.get("payload") if isinstance(c_data.get("payload"), dict) else c_data
                ts_raw = c_data.get("event_time") or c_data.get("ts") or c_data.get("timestamp") or None

            if ts_raw is None:
                ts_raw = payload.get("event_time") or payload.get("ts") or payload.get("timestamp") or None

            if ts_raw is None:
                ts = pd.Timestamp.now(tz="UTC")
            elif isinstance(ts_raw, (int, float)):
                ts = pd.to_datetime(ts_raw, unit="s" if ts_raw < 1e11 else "ms", utc=True)
            else:
                ts = pd.to_datetime(ts_raw, utc=True)

            open_p = float(payload.get("open", 0.0))
            high_p = float(payload.get("high", open_p))
            low_p = float(payload.get("low", open_p))
            close_p = float(payload.get("close", open_p))
            vol = float(payload.get("volume", 1.0))
            amt = float(payload.get("amount", close_p * vol))
            records.append({
                "timestamps": ts,
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": vol,
                "amount": amt,
            })

        df = pd.DataFrame(records)
        lookback = len(df)
        x_df = df[["open", "high", "low", "close", "volume", "amount"]]
        x_timestamp = df["timestamps"]

        # Derive future timestamps
        if lookback >= 2:
            step = df["timestamps"].iloc[-1] - df["timestamps"].iloc[-2]
        else:
            step = pd.Timedelta(minutes=5)
        last_t = df["timestamps"].iloc[-1]
        y_timestamp = pd.Series([last_t + step * (i + 1) for i in range(pred_len)])

        _t0 = __import__('time').perf_counter()
        with _infer_lock, torch.no_grad():
            pred_df = predictor.predict(
                df=x_df,
                x_timestamp=x_timestamp,
                y_timestamp=y_timestamp,
                pred_len=pred_len,
                T=0.6,
                top_p=0.85,
                sample_count=1,
                verbose=False,
            )
        _record_kronos(True, (__import__('time').perf_counter() - _t0) * 1000.0)
        return pred_df
    except Exception as e:
        global _failure_traced
        _record_kronos(False, 0.0, f"{type(e).__name__}")
        logger.warning(f"[Kronos] Prediction failed: {e}", exc_info=not _failure_traced)
        _failure_traced = True
        return None


# -----------------------------------------------------------------------------
# Kronos Signal Aggregator & TTL Cache for Autonomous Trading
# -----------------------------------------------------------------------------
_kronos_signal_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_KRONOS_CACHE_TTL = 180.0  # base model is ~5x slower than small: forecast each market at most every 3 min


def evaluate_kronos_market_signal(
    instrument_id: str,
    candles: list[dict[str, Any]],
    current_price: float,
    pred_len: int = 6,
) -> dict[str, Any]:
    """Evaluate Kronos Foundation Model trajectory and generate institutional signal.

    Returns:
        dict with keys:
            - 'signal': 'BULLISH' | 'BEARISH' | 'NEUTRAL'
            - 'expected_move_pct': float (predicted % move over forecast horizon)
            - 'forecast_price': float
            - 'confidence': float (0.0 to 1.0)
            - 'trajectory': list of float close prices
            - 'insight': human-readable summary
    """
    import time

    now_t = time.time()
    cached = _kronos_signal_cache.get(instrument_id)
    if cached and (now_t - cached[0] < _KRONOS_CACHE_TTL):
        return cached[1]

    if not candles or len(candles) < 25 or current_price <= 0:
        return {
            "signal": "NEUTRAL",
            "expected_move_pct": 0.0,
            "forecast_price": current_price,
            "confidence": 0.0,
            "trajectory": [],
            "insight": "Insufficient candle depth for Kronos evaluation",
        }

    pred_df = predict_candles_forecast(candles, pred_len=pred_len)
    if pred_df is None or pred_df.empty:
        return {
            "signal": "NEUTRAL",
            "expected_move_pct": 0.0,
            "forecast_price": current_price,
            "confidence": 0.0,
            "trajectory": [],
            "insight": "Kronos inference skipped or unavailable",
        }

    try:
        closes = [float(x) for x in pred_df["close"].tolist()]
        avg_future_close = sum(closes) / len(closes)
        end_close = closes[-1]
        
        # Predicted percentage delta
        end_delta_pct = ((end_close - current_price) / current_price) * 100.0
        avg_delta_pct = ((avg_future_close - current_price) / current_price) * 100.0

        # Sign agreement check: did the trajectory move consistently in one direction?
        # Commodities (Gold/Silver) have tighter 30m % ranges than crypto, so use 0.10% vs 0.15%.
        is_metal_or_macro = not instrument_id.endswith("-USDT")
        move_thresh = 0.10 if is_metal_or_macro else 0.15
        bullish_bars = sum(1 for c in closes if c > current_price)
        bearish_bars = sum(1 for c in closes if c < current_price)

        if end_delta_pct >= move_thresh and avg_delta_pct > 0 and bullish_bars >= 4:
            sig = "BULLISH"
            conf = min(0.95, round(0.52 + abs(end_delta_pct) * (0.65 if is_metal_or_macro else 0.50), 2))
            insight = f"Kronos Foundation Model: Bullish trajectory ({end_delta_pct:+.2f}% exp move, {bullish_bars}/{len(closes)} bars positive)"
        elif end_delta_pct <= -move_thresh and avg_delta_pct < 0 and bearish_bars >= 4:
            sig = "BEARISH"
            conf = min(0.95, round(0.52 + abs(end_delta_pct) * (0.65 if is_metal_or_macro else 0.50), 2))
            insight = f"Kronos Foundation Model: Bearish trajectory ({end_delta_pct:+.2f}% exp move, {bearish_bars}/{len(closes)} bars negative)"
        else:
            sig = "NEUTRAL"
            conf = 0.50
            insight = f"Kronos Foundation Model: Range/neutral path ({end_delta_pct:+.2f}% drift)"

        res = {
            "signal": sig,
            "expected_move_pct": round(end_delta_pct, 3),
            "forecast_price": round(end_close, 4),
            "confidence": conf,
            "trajectory": [round(c, 4) for c in closes],
            "insight": insight,
        }
        _kronos_signal_cache[instrument_id] = (now_t, res)
        return res
    except Exception as e:
        logger.warning(f"[Kronos] Signal evaluation error: {e}")
        return {
            "signal": "NEUTRAL",
            "expected_move_pct": 0.0,
            "forecast_price": current_price,
            "confidence": 0.0,
            "trajectory": [],
            "insight": f"Kronos signal parse failed: {e}",
        }



# -----------------------------------------------------------------------------
# Non-blocking access for latency-critical loops (position management, stops).
# Kronos-base takes seconds per forecast; those loops must never wait for it. They read the last forecast
# (if younger than _KRONOS_STALE_OK_S) and a single background worker refreshes it.
# -----------------------------------------------------------------------------
_KRONOS_STALE_OK_S = 600.0
_bg_pending: set[str] = set()
_bg_lock = threading.Lock()
_bg_executor: Any = None


def kronos_signal_nonblocking(instrument_id: str, candles: list[dict[str, Any]], current_price: float,
                              pred_len: int = 6) -> dict[str, Any]:
    """Last cached forecast (<= 10 min old) or {} right away; schedules a refresh when it is past the TTL."""
    import time
    from concurrent.futures import ThreadPoolExecutor

    global _bg_executor
    cached = _kronos_signal_cache.get(instrument_id)
    age = time.time() - cached[0] if cached else None
    if age is None or age >= _KRONOS_CACHE_TTL:
        with _bg_lock:
            if instrument_id not in _bg_pending:
                _bg_pending.add(instrument_id)
                if _bg_executor is None:
                    _bg_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kronos-bg")
                snap = list(candles)

                def _job() -> None:
                    try:
                        evaluate_kronos_market_signal(instrument_id, snap, current_price, pred_len)
                    finally:
                        with _bg_lock:
                            _bg_pending.discard(instrument_id)

                _bg_executor.submit(_job)
    if cached and age is not None and age < _KRONOS_STALE_OK_S:
        return cached[1]
    return {}
