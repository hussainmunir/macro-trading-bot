"""Best-effort Discord webhook notifications.

The webhook URL is read from env ``DISCORD_WEBHOOK_URL`` only; it is never logged, stored or echoed.
Messages are sent from a single background thread so trading never waits on Discord.  No URL = no-op.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
import urllib.request

_COLORS = {"info": 0x3B82F6, "success": 0x22C55E, "warning": 0xF59E0B, "critical": 0xEF4444}
_q: "queue.Queue[dict]" = queue.Queue(maxsize=500)
_worker: threading.Thread | None = None
_lock = threading.Lock()
stats = {"sent": 0, "failed": 0, "dropped": 0, "last_error": None}


def enabled() -> bool:
    return bool(os.environ.get("DISCORD_WEBHOOK_URL", "").strip())


def _post(payload: dict) -> None:
    url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        return
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "trading-bot-alerts/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                r.read()
            stats["sent"] += 1
            return
        except urllib.error.HTTPError as e:
            if e.code == 429:
                try:
                    time.sleep(min(10.0, float(json.loads(e.read() or b"{}").get("retry_after", 2))))
                except Exception:
                    time.sleep(2)
                continue
            stats["last_error"] = f"HTTP {e.code}"
            break
        except Exception as e:  # network errors
            stats["last_error"] = type(e).__name__
            time.sleep(1 + attempt)
    stats["failed"] += 1


def _run() -> None:
    while True:
        payload = _q.get()
        _post(payload)
        time.sleep(0.6)  # stay well under Discord's 5 req / 2 s webhook limit


def send(title: str, detail: str = "", severity: str = "info") -> bool:
    """Queue a message. Returns False when no webhook is configured or the queue is full."""
    global _worker
    if not enabled():
        return False
    payload = {"embeds": [{"title": str(title)[:250], "description": str(detail)[:3500],
                           "color": _COLORS.get(severity, _COLORS["info"])}]}
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="discord-notify", daemon=True)
            _worker.start()
    try:
        _q.put_nowait(payload)
        return True
    except queue.Full:
        stats["dropped"] += 1
        return False
