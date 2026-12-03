"""Jarvis: a conversational assistant that operates the bot through tools.

The language model never touches the bot directly. Each turn it answers with ONE JSON object:
  {"tool": "<name>", "args": {...}}                        -> we run the tool and give it the result
  {"reply": "<markdown answer>", "speak": "<1-3 spoken sentences>"} -> final answer for the user
Tools that change anything (open/close a trade, pause the bot) do not act: they create a PENDING action that the
user must confirm in the UI (POST /api/v1/jarvis/confirm). Read tools run immediately.

Models: the free OpenAI-compatible endpoints first (same list as the position advisor), Groq, then Claude only
when every free model failed (Claude credits are a paid fallback).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from trading_platform.agents import ai_model_policy, ai_status, claude_budget
from trading_platform.agents.position_advisor import _post, openai_compat_endpoints

REPO_ROOT = Path(__file__).resolve().parents[3]
NOTES_PATH = REPO_ROOT / "data" / "jarvis_notes.json"
MAX_STEPS = 6
MAX_HISTORY = 16
PENDING_TTL_S = 900.0
TOOL_RESULT_CHARS = 3500


@dataclass
class Tool:
    name: str
    description: str
    args: str  # human-readable arg spec for the prompt
    fn: Callable[[dict[str, Any]], Any]
    needs_confirm: bool = False
    summarize: Callable[[dict[str, Any]], str] | None = None  # for confirm tools: what will happen


@dataclass
class Session:
    history: list[dict[str, str]] = field(default_factory=list)
    updated: float = field(default_factory=time.time)


class JarvisAssistant:
    def __init__(self, tools: list[Tool], notes_path: Path = NOTES_PATH,
                 llm: Callable[[list[dict[str, str]]], tuple[str, str]] | None = None) -> None:
        self.tools = {t.name: t for t in tools}
        self.notes_path = notes_path
        self.sessions: dict[str, Session] = {}
        self.pending: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._llm = llm or chat_completion
        self.tools["remember"] = Tool("remember", "Save a fact or preference the user asks you to remember.",
                                      '{"note": str}', self._remember)

    # --- notes (personal memory) ------------------------------------------------
    def notes(self) -> list[str]:
        try:
            return [str(n) for n in json.loads(self.notes_path.read_text(encoding="utf-8"))][-30:]
        except (OSError, ValueError):
            return []

    def _remember(self, args: dict[str, Any]) -> dict[str, Any]:
        note = str(args.get("note") or "").strip()[:300]
        if not note:
            return {"ok": False, "error": "empty note"}
        notes = self.notes() + [note]
        self.notes_path.parent.mkdir(parents=True, exist_ok=True)
        self.notes_path.write_text(json.dumps(notes[-30:], indent=2), encoding="utf-8")
        return {"ok": True, "saved": note}

    # --- prompt -----------------------------------------------------------------
    def system_prompt(self) -> str:
        tool_lines = "\n".join(
            f"- {t.name} {t.args}: {t.description}" + (" [creates a pending action the user must confirm]" if t.needs_confirm else "")
            for t in self.tools.values())
        notes = self.notes()
        return (
            "You are JARVIS, the personal assistant built into the user's paper-trading bot. You are calm, direct and "
            "precise, like a capable chief of staff. You can see and operate the bot ONLY through these tools:\n"
            f"{tool_lines}\n\n"
            "Protocol - every message you send is exactly ONE JSON object and nothing else:\n"
            '  {"tool": "<name>", "args": {...}}   to use a tool (you will get its result back), or\n'
            '  {"reply": "<answer in markdown>", "speak": "<the same answer in 1-3 short spoken sentences>"} to answer.\n'
            "Rules:\n"
            "- Use tools for any fact about markets, positions, trades or the bot. Never invent numbers.\n"
            "- When asked for trade ideas: scan or analyse first, then propose at most the best 1-2 with entry, stop, "
            "target, reward/risk and the evidence for and against. If nothing has an edge, say so - 'no trade' is a "
            "valid answer. Respect the bot's own gates (daily trend, disabled setups, repeat-loss guard).\n"
            "- To actually open/close a trade or pause the bot, call the action tool; it only creates a pending "
            "action - tell the user to press Confirm. Never claim it is done.\n"
            "- This is a paper-trading bot; you are not a licensed advisor, keep that in mind for real-money questions.\n"
            "- Keep replies short and scannable: bullets and small tables. Spoken text has no markdown or symbols.\n"
            + (f"\nThings the user asked you to remember:\n- " + "\n- ".join(notes) if notes else "")
        )

    # --- main loop ----------------------------------------------------------------
    def chat(self, message: str, session_id: str = "default") -> dict[str, Any]:
        with self._lock:
            sess = self.sessions.setdefault(session_id, Session())
            self._expire_pending()
        sess.history.append({"role": "user", "content": message.strip()[:2000]})
        steps: list[dict[str, Any]] = []
        actions: list[dict[str, Any]] = []
        work = list(sess.history[-MAX_HISTORY:])
        model = ""
        for _ in range(MAX_STEPS):
            raw, model = self._llm([{"role": "system", "content": self.system_prompt()}] + work)
            obj = parse_json_object(raw)
            if obj is None:  # plain text, or a reply JSON cut off by the token limit: salvage the text
                reply, speak = salvage_reply(raw)
                return self._finish(sess, reply or "I could not form an answer.", speak, steps, actions, model)
            if "tool" in obj:
                name = str(obj.get("tool"))
                args = obj.get("args") if isinstance(obj.get("args"), dict) else {}
                result = self._run_tool(name, args, actions)
                steps.append({"tool": name, "args": args, "ok": not (isinstance(result, dict) and result.get("error"))})
                work.append({"role": "assistant", "content": json.dumps({"tool": name, "args": args})})
                work.append({"role": "user", "content": f"TOOL RESULT {name}: " + _clip(result)})
                continue
            return self._finish(sess, str(obj.get("reply") or obj.get("answer") or raw), obj.get("speak"),
                                steps, actions, model)
        return self._finish(sess, "I ran out of steps before finishing. Ask me again more specifically.", None,
                            steps, actions, model)

    def _finish(self, sess: Session, reply: str, speak: Any, steps: list, actions: list, model: str) -> dict[str, Any]:
        sess.history.append({"role": "assistant", "content": reply})
        sess.history[:] = sess.history[-MAX_HISTORY:]
        sess.updated = time.time()
        spoken = str(speak).strip() if speak else _speakable(reply)
        return {"reply": reply, "speak": spoken, "steps": steps, "pending_actions": actions, "model": model}

    def _run_tool(self, name: str, args: dict[str, Any], actions: list[dict[str, Any]]) -> Any:
        tool = self.tools.get(name)
        if tool is None:
            return {"error": f"unknown tool {name}; available: {', '.join(self.tools)}"}
        if tool.needs_confirm:
            summary = tool.summarize(args) if tool.summarize else f"{name} {json.dumps(args)}"
            pid = uuid.uuid4().hex[:10]
            act = {"id": pid, "tool": name, "args": args, "summary": summary, "created": time.time()}
            with self._lock:
                self.pending[pid] = act
            actions.append({k: act[k] for k in ("id", "tool", "args", "summary")})
            return {"pending": True, "id": pid, "summary": summary,
                    "note": "Not executed. The user must press Confirm in the Jarvis panel."}
        try:
            return tool.fn(args)
        except Exception as exc:  # tool errors go back to the model, not to the user as a crash
            return {"error": f"{type(exc).__name__}: {exc}"[:300]}

    def confirm(self, action_id: str) -> dict[str, Any]:
        with self._lock:
            self._expire_pending()
            act = self.pending.pop(action_id, None)
        if act is None:
            return {"ok": False, "error": "No such pending action (expired or already handled)."}
        try:
            return {"ok": True, "summary": act["summary"], "result": self.tools[act["tool"]].fn(act["args"])}
        except Exception as exc:
            return {"ok": False, "summary": act["summary"], "error": f"{type(exc).__name__}: {exc}"[:300]}

    def cancel(self, action_id: str) -> bool:
        with self._lock:
            return self.pending.pop(action_id, None) is not None

    def _expire_pending(self) -> None:
        now = time.time()
        for k in [k for k, v in self.pending.items() if now - v["created"] > PENDING_TTL_S]:
            self.pending.pop(k, None)

    def reset(self, session_id: str = "default") -> None:
        self.sessions.pop(session_id, None)


# --- helpers ------------------------------------------------------------------------
def parse_json_object(raw: str) -> dict[str, Any] | None:
    """First JSON object in the text (models wrap it in prose or code fences)."""
    if not raw:
        return None
    s = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    start = s.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(s)):
            c = s[i]
            if in_str:
                esc = (c == "\\") and not esc
                if c == '"' and not esc:
                    in_str = False
                elif c != "\\":
                    esc = False
                continue
            if c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(s[start:i + 1])
                        if isinstance(obj, dict) and ({"tool", "reply", "answer"} & set(obj)):
                            return obj
                    except ValueError:
                        pass
                    break
        start = s.find("{", start + 1)
    return None


def _json_str_field(raw: str, key: str) -> str | None:
    m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)' % key, raw, flags=re.S)
    if not m:
        return None
    body = m.group(1)
    for cut in range(len(body), max(len(body) - 6, -1), -1):  # a truncated escape at the end
        try:
            return json.loads('"' + body[:cut] + '"')
        except ValueError:
            continue
    return body


def salvage_reply(raw: str) -> tuple[str, str | None]:
    """Text of a malformed/truncated {"reply": ...} answer, else the raw text."""
    reply = _json_str_field(raw, "reply")
    if reply is None:
        return raw.strip(), None
    return reply.strip(), _json_str_field(raw, "speak")


def _clip(result: Any) -> str:
    try:
        txt = json.dumps(result, default=str)
    except (TypeError, ValueError):
        txt = str(result)
    return txt if len(txt) <= TOOL_RESULT_CHARS else txt[:TOOL_RESULT_CHARS] + "...(truncated)"


def _speakable(text: str) -> str:
    t = re.sub(r"[`*_#|>]+", " ", text)
    t = re.sub(r"\s+", " ", t).strip()
    parts = re.split(r"(?<=[.!?])\s", t)
    return " ".join(parts[:3])[:400]


# --- model calls --------------------------------------------------------------------
_HEADERS = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "MacroTradingBot/1.0"}


def chat_completion(messages: list[dict[str, str]], timeout: float = 25.0) -> tuple[str, str]:
    """Free models first, then Groq, then Claude (paid) as the last resort. Returns (text, model label)."""
    errors: list[str] = []
    # chat wants fast instruction-following models: reasoning models (long hidden thoughts) go last
    eps = sorted(openai_compat_endpoints(), key=lambda e: "nemotron" in e[1].lower() or "reasoning" in e[1].lower())
    for lbl, m, k, base in eps:
        host = urlparse(base).netloc or "openai-compat"
        if not ai_status.is_model_healthy_for_routing(f"{host}:{m}"):
            continue
        payload: dict[str, Any] = {"model": m, "messages": messages, "temperature": 0.3, "max_tokens": 2000}
        if "nemotron" in m.lower():
            payload["reasoning_budget"] = 512
        t0 = time.perf_counter()
        try:
            res = _post(base.rstrip("/") + "/v1/chat/completions", payload,
                        {**_HEADERS, "Authorization": f"Bearer {k}"}, timeout)
            msg = res.get("choices", [{}])[0].get("message", {}) or {}
            out = str(msg.get("content") or "").strip()
            if parse_json_object(out) is None:
                # reasoning models: accept the reasoning text only if it ends in a protocol JSON object
                thought = str(msg.get("reasoning_content") or msg.get("reasoning") or "")
                obj = parse_json_object(thought[-3000:])
                if obj is not None:
                    out = json.dumps(obj)
                elif not out:
                    raise ValueError("no answer (reasoning only)")
            ai_status.record(host, m, True, (time.perf_counter() - t0) * 1000.0, None, host)
            return out, lbl
        except Exception as exc:  # noqa: BLE001
            ai_status.record(host, m, False, (time.perf_counter() - t0) * 1000.0, type(exc).__name__, host)
            errors.append(f"{lbl}: {type(exc).__name__}")
    gkey = os.getenv("GROQ_API_KEY", "").strip()
    if gkey:
        for m in (os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(),):
            try:
                res = _post("https://api.groq.com/openai/v1/chat/completions",
                            {"model": m, "messages": messages, "temperature": 0.3, "max_tokens": 2000},
                            {**_HEADERS, "Authorization": f"Bearer {gkey}"}, timeout)
                return str(res["choices"][0]["message"]["content"]).strip(), f"groq:{m}"
            except Exception as exc:  # noqa: BLE001
                errors.append(f"groq:{m}: {type(exc).__name__}")
    key = (os.getenv("ANTHROPIC_AUTH_TOKEN", "") or os.getenv("ANTHROPIC_API_KEY", "")).strip()
    base = os.getenv("ANTHROPIC_BASE_URL", "https://api.fableaiapi.com").strip()
    if key:
        for m in (os.getenv("ANTHROPIC_FALLBACK_MODEL", "claude-haiku-5-5").strip(),
                  os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip()):
            if not m or not ai_model_policy.is_model_enabled(f"claude:{m}"):
                continue
            try:
                return _claude_chat(messages, m, key, base, timeout, purpose="jarvis_chat"), f"claude:{m}"
            except Exception as exc:  # noqa: BLE001
                errors.append(f"claude:{m}: {type(exc).__name__}")
    raise RuntimeError("no AI model available: " + "; ".join(errors or ["no API keys configured"]))


@claude_budget.metered
def _claude_chat(messages: list[dict[str, str]], model: str, key: str, base: str, timeout: float) -> str:
    system = "\n".join(x["content"] for x in messages if x["role"] == "system")
    convo = [x for x in messages if x["role"] != "system"]
    data = _post(base.rstrip("/") + "/v1/messages",
                 {"model": model, "max_tokens": 1200, "temperature": 0.3, "system": system, "messages": convo},
                 {"Authorization": f"Bearer {key}", "x-api-key": key, "anthropic-version": "2023-06-01",
                  "content-type": "application/json", "User-Agent": "MacroTradingBot/1.0"}, timeout)
    claude_budget.note_usage(claude_budget.current_purpose(), data.get("usage"))
    return "".join(str(b.get("text", "")) for b in data.get("content", []) if isinstance(b, dict)).strip()
