"""Operator alert center: durable, de-duplicated, with an unread pointer.

Alerts are raised by the server (trade opened/closed, supervisor pauses, research failures, setting
changes with the caller's address, kill-switch / autopilot toggles).  Stored as JSON lines so a
restart keeps history; `read_seq` marks everything at or below it as read.
"""
from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SEVERITIES = ("info", "success", "warning", "critical")


class AlertCenter:
    def __init__(self, path: Path = Path("data/alerts.jsonl"), state_path: Path = Path("data/alerts_state.json"),
                 max_items: int = 300) -> None:
        self.path, self.state_path, self.max_items = path, state_path, max_items
        self._lock = threading.Lock()
        self._items: list[dict[str, Any]] = []
        self._keys: set[str] = set()
        self._seq = 0
        self._read_seq = 0
        self._load()

    def _load(self) -> None:
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines()[-self.max_items:]:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                self._items.append(item)
                self._seq = max(self._seq, int(item.get("seq", 0)))
                if item.get("key"):
                    self._keys.add(item["key"])
        except OSError:
            pass
        try:
            self._read_seq = int(json.loads(self.state_path.read_text(encoding="utf-8")).get("read_seq", 0))
        except (OSError, ValueError):
            self._read_seq = 0

    def raise_alert(self, kind: str, severity: str, title: str, detail: str = "", key: str | None = None) -> dict[str, Any] | None:
        """Record an alert.  If `key` was seen before it is skipped (returns None)."""
        severity = severity if severity in SEVERITIES else "info"
        with self._lock:
            if key and key in self._keys:
                return None
            self._seq += 1
            item = {"seq": self._seq, "time": datetime.now(UTC).isoformat(), "kind": kind,
                    "severity": severity, "title": title, "detail": detail, "key": key}
            self._items.append(item)
            if key:
                self._keys.add(key)
            if len(self._items) > self.max_items:
                self._items = self._items[-self.max_items:]
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(item) + "\n")
            except OSError:
                pass  # alerting must never break trading
            return item

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            out = [dict(i, unread=i["seq"] > self._read_seq) for i in reversed(self._items[-limit:])]
        return out

    def unread_count(self) -> int:
        with self._lock:
            return sum(1 for i in self._items if i["seq"] > self._read_seq)

    def mark_all_read(self) -> None:
        with self._lock:
            self._read_seq = self._seq
            try:
                self.state_path.parent.mkdir(parents=True, exist_ok=True)
                self.state_path.write_text(json.dumps({"read_seq": self._read_seq}), encoding="utf-8")
            except OSError:
                pass


alert_center = AlertCenter()


def raise_alert(kind: str, severity: str, title: str, detail: str = "", key: str | None = None) -> dict[str, Any] | None:
    try:
        item = alert_center.raise_alert(kind, severity, title, detail, key)
    except Exception:  # pragma: no cover - alerts are best-effort
        return None
    # Mirror risk / safety alerts and anything critical to Discord (no-op without a webhook).
    if item is not None and (kind in DISCORD_KINDS or severity == "critical"):
        try:
            from trading_platform.api import discord_notify
            discord_notify.send(title, detail, severity)
        except Exception:
            pass
    return item


DISCORD_KINDS = {"risk", "safety"}  # fills (opens/closes) are sent from place_order
