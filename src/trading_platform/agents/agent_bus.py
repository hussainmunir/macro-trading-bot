"""Decentralized Inter-Agent Communication Bus & Collective Memory Blackboard.

Enables agents in the swarm to communicate with each other in real-time:
1. Blackboard Workspace:
   - Agents post their findings, observations, and hypotheses (e.g. TechnicalScout posts a breakout,
     MacroAgent posts a Treasury yield spike, RiskAgent posts an order book toxicity warning).
   - Downstream agents read other agents' messages and adjust their analysis, preventing biased
     or isolated decisions.
2. Structured Agent-to-Agent Messages:
   - Typed messages with sender, recipient (or broadcast), intent, payload, conviction, and expiration.
3. Swarm Event Dispatch:
   - Seamlessly pushes inter-agent debate and consensus dialogues to the Swarm visualization UI.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class SwarmMessage:
    msg_id: str
    sender_agent: str
    recipient_agent: str  # specific agent name or "*" for broadcast
    instrument_id: str
    intent: str  # "OPINION", "WARNING", "CONTRARIAN_CRITIQUE", "CONFIRMATION", "VETO"
    content: str
    confidence: float
    timestamp_utc: str
    metadata: dict[str, Any] = field(default_factory=dict)
    ttl_seconds: float = 300.0  # Messages expire after 5 minutes by default

    def is_expired(self) -> bool:
        try:
            created_dt = datetime.fromisoformat(self.timestamp_utc)
            return (datetime.now(timezone.utc) - created_dt).total_seconds() > self.ttl_seconds
        except Exception:
            return False


class CollectiveAgentBlackboard:
    """Thread-safe Blackboard and message broker for inter-agent communication."""

    def __init__(self, max_history: int = 500) -> None:
        self._lock = threading.Lock()
        self._messages: deque[SwarmMessage] = deque(maxlen=max_history)
        self._agent_states: dict[str, dict[str, Any]] = {}
        self._instrument_blackboards: dict[str, dict[str, Any]] = {}
        self._seq = 0

    def publish_message(
        self,
        sender_agent: str,
        recipient_agent: str,
        instrument_id: str,
        intent: str,
        content: str,
        confidence: float = 0.8,
        metadata: dict[str, Any] | None = None,
        ttl_seconds: float = 300.0,
    ) -> SwarmMessage:
        """Publish a message from one agent to another or to the entire swarm."""
        now_utc = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._seq += 1
            msg = SwarmMessage(
                msg_id=f"msg_{self._seq}_{int(time.time()*1000)%10000}",
                sender_agent=sender_agent,
                recipient_agent=recipient_agent,
                instrument_id=instrument_id,
                intent=intent,
                content=content[:300],
                confidence=round(confidence, 2),
                timestamp_utc=now_utc,
                metadata=metadata or {},
                ttl_seconds=ttl_seconds,
            )
            self._messages.append(msg)

            # Update instrument blackboard state
            if instrument_id:
                if instrument_id not in self._instrument_blackboards:
                    self._instrument_blackboards[instrument_id] = {
                        "updated_at": now_utc,
                        "latest_signals": {},
                        "active_debates": [],
                    }
                inst_bb = self._instrument_blackboards[instrument_id]
                inst_bb["updated_at"] = now_utc
                inst_bb["latest_signals"][sender_agent] = {
                    "intent": intent,
                    "content": content,
                    "confidence": confidence,
                    "time": now_utc,
                }

        # Also push to dashboard_api swarm visual feed if available
        try:
            from trading_platform.api.dashboard_api import swarm_emit
            # Map agent names to visual nodes:
            # feeds, scanner, setups, policy, risk, aigate, venue, guardian, operator, research, health
            node_map = {
                "technical_analyst": "setups",
                "macro_analyst": "feeds",
                "risk_critic": "risk",
                "ai_judge": "aigate",
                "domain_scout": "scanner",
                "whale_scanner": "scanner",
                "position_advisor": "guardian",
            }
            src_node = node_map.get(sender_agent, "scanner")
            dst_node = node_map.get(recipient_agent, "aigate" if recipient_agent == "*" else "setups")
            tone = "bad" if intent in ("WARNING", "VETO") else ("ok" if intent == "CONFIRMATION" else "dim")
            swarm_emit(src_node, dst_node, tone, f"[{sender_agent} -> {recipient_agent}] {content}", instrument_id, "swarm_comm")
        except Exception:
            pass

        return msg

    def get_messages_for_instrument(
        self,
        instrument_id: str,
        limit: int = 20,
        unexpired_only: bool = True,
    ) -> list[SwarmMessage]:
        """Fetch all recent communication regarding an instrument from all agents."""
        with self._lock:
            res: list[SwarmMessage] = []
            for msg in reversed(self._messages):
                if msg.instrument_id == instrument_id:
                    if unexpired_only and msg.is_expired():
                        continue
                    res.append(msg)
                    if len(res) >= limit:
                        break
            return res

    def get_blackboard_context(self, instrument_id: str) -> dict[str, Any]:
        """Get the synthesized collective context that all agents have posted for an instrument."""
        with self._lock:
            bb = self._instrument_blackboards.get(instrument_id, {})
            return {
                "instrument_id": instrument_id,
                "latest_signals": dict(bb.get("latest_signals", {})),
                "updated_at": bb.get("updated_at"),
            }

    def clear(self) -> None:
        with self._lock:
            self._messages.clear()
            self._instrument_blackboards.clear()


# Global Singleton Agent Blackboard instance
agent_blackboard = CollectiveAgentBlackboard()
