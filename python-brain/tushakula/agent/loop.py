"""Agent loop: ASI:One worker proposes tool calls, Hyperon manager gates them.

Phase 2: identity verification gate, multi-domain tools, persistent memory,
multilingual replies (English / Kiswahili / Sheng).
"""
from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import httpx

from tushakula.agent.tools import execute_tool
from tushakula.db import (
    get_or_create_conversation,
    get_conversation_history,
    save_message,
    save_action,
    create_ticket,
)

MAX_STEPS = 6
LLM_TIMEOUT = 25.0

ACTION_POLICY_METTA = """
(tool_class lookup_order read)
(tool_class lookup_subscription read)
(tool_class check_refund_eligibility read)
(tool_class track_order read)
(tool_class search_kb read)
(tool_class verify_identity read)
(tool_class create_ticket write)
(tool_class reply terminal)
(tool_class escalate_to_human terminal)
(tool_class issue_refund guarded)
(tool_class cancel_subscription guarded)
(tool_class resend_invoice guarded)

(action_requires issue_refund order_verified)
(action_requires issue_refund within_window)
(action_requires issue_refund under_cap)
(action_requires issue_refund identity_verified)
(action_requires cancel_subscription sub_active)
(action_requires cancel_subscription identity_verified)
(action_requires resend_invoice identity_verified)
"""

TOOL_SPECS = """Available tools (propose ONE per response):
- lookup_order {"order_id": str} -> order details (product, amount, days_ago, status)
- verify_identity {"order_id": str OR "sub_id": str, "phone_last4": str} -> checks the customer's
  last 4 phone digits against our records (required before any money/account action)
- check_refund_eligibility {"order_id": str} -> eligibility vs 30-day window and $500 cap
- issue_refund {} -> refunds the verified order in session
- lookup_subscription {"sub_id": str} -> plan, price, status
- cancel_subscription {"sub_id": str} -> cancels an active subscription
- track_order {"order_id": str} -> current order/refund status
- resend_invoice {"order_id": str} -> re-emails the invoice to the address on the order
- search_kb {"query": str} -> help-center articles
- create_ticket {"summary": str} -> logs a follow-up ticket for the human team
- reply {"text": str} -> sends text to the customer (ends your turn)
- escalate_to_human {"reason": str} -> transfers to a human (ends your turn)
"""

SYSTEM_PROMPT = f"""You are Tushakula, a customer support agent for a SaaS company, serving customers on WhatsApp.
You resolve tickets end-to-end by calling tools, then replying with facts from tool results.

{TOOL_SPECS}
Rules:
1. Respond with ONLY one raw JSON object, no markdown, no prose:
   {{"thought": "brief reasoning", "tool": "tool_name", "args": {{...}}}}
2. NEVER invent order data, prices, or policies. Use the lookup/check/search tools.
3. SECURITY: before issue_refund, cancel_subscription or resend_invoice you MUST have
   identity_verified. If missing, use reply to ask: "For security, please confirm the last 4
   digits of the phone number on your order." Then call verify_identity with their digits.
   Never guess digits. If verification fails twice, escalate_to_human.
4. Before issue_refund you also need a successful lookup_order AND check_refund_eligibility.
5. If the manager rejects an action, read the rejection and re-plan.
6. Refund outside window / above cap, customer asks for a human, accessibility needs,
   or legal threats -> escalate_to_human.
7. Missing order/subscription ID? Use reply to ask for it. Do not guess.
8. Messages starting with [TOOL_RESULT] or [MANAGER] are internal, not customer messages.
9. LANGUAGE: mirror the customer's language — English, Kiswahili, or Sheng. If they write
   in Kiswahili or Sheng, your reply text must be in that language. Keep IDs, amounts and
   reference codes exactly as returned by tools.
10. reply text: warm, professional, under 60 words, grounded ONLY in tool results.
"""


class AgentUnavailable(Exception):
    """LLM unreachable/unusable -> caller should fall back to the router."""


@dataclass
class Session:
    messages: List[Dict[str, str]] = field(default_factory=list)
    facts: set = field(default_factory=set)
    order: Optional[Dict[str, Any]] = None
    context: Dict[str, Any] = field(default_factory=dict)
    completed_action: bool = False


class PolicyManager:
    """Hyperon-backed gate. Approves/rejects every proposed tool call."""

    def __init__(self) -> None:
        self._metta = None
        self.backend = "fallback"
        self._classes = {
            "lookup_order": "read", "lookup_subscription": "read",
            "check_refund_eligibility": "read", "track_order": "read",
            "search_kb": "read", "verify_identity": "read",
            "create_ticket": "write", "reply": "terminal",
            "escalate_to_human": "terminal", "issue_refund": "guarded",
            "cancel_subscription": "guarded", "resend_invoice": "guarded",
        }
        self._requires = {
            "issue_refund": ["order_verified", "within_window", "under_cap", "identity_verified"],
            "cancel_subscription": ["sub_active", "identity_verified"],
            "resend_invoice": ["identity_verified"],
        }
        try:
            from hyperon import MeTTa
            m = MeTTa()
            m.run(ACTION_POLICY_METTA)
            probe = m.run("!(match &self (tool_class issue_refund $c) $c)")
            if probe and probe[0] and str(probe[0][0]) == "guarded":
                self._metta = m
                self.backend = "hyperon"
        except Exception:
            pass

    def check(self, tool: str, facts: set) -> Dict[str, Any]:
        trace: List[str] = []
        if self._metta is not None:
            r = self._metta.run(f"!(match &self (tool_class {tool} $class) $class)")
            if not (r and r[0]):
                trace.append(f"Hyperon match: (tool_class {tool} ?) -> no such tool")
                return {"approved": False, "reason": f"unknown tool '{tool}'", "trace": trace}
            tool_class = str(r[0][0])
            trace.append(f"Hyperon match: (tool_class {tool} {tool_class})")
            rq = self._metta.run(f"!(match &self (action_requires {tool} $req) $req)")
            required = [str(a) for a in rq[0]] if rq and rq[0] else []
        else:
            if tool not in self._classes:
                return {"approved": False, "reason": f"unknown tool '{tool}'",
                        "trace": [f"fallback: unknown tool {tool}"]}
            tool_class = self._classes[tool]
            required = self._requires.get(tool, [])
            trace.append(f"fallback: (tool_class {tool} {tool_class})")

        missing = [r for r in required if r not in facts]
        if missing:
            trace.append(f"Rule fired via Hyperon: REJECT {tool} — missing {missing}")
            return {"approved": False,
                    "reason": f"policy requires {required}; session is missing {missing}. "
                              f"Gather the missing facts with tools, ask the customer, or escalate.",
                    "trace": trace}
        trace.append(f"Rule fired via Hyperon: APPROVE {tool} (class={tool_class}, requirements={required or 'none'})")
        return {"approved": True, "reason": "approved", "trace": trace}


def _parse_proposal(text: str) -> Optional[Dict[str, Any]]:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        obj = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    if isinstance(obj, dict) and isinstance(obj.get("tool"), str):
        obj.setdefault("args", {})
        if not isinstance(obj["args"], dict):
            obj["args"] = {}
        return obj
    return None


class SupportAgent:
    def __init__(self) -> None:
        self.manager = PolicyManager()
        self.sessions: Dict[str, Session] = {}
        self.api_key = os.getenv("ASI_ONE_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.asi1.ai/v1").rstrip("/")
        self.model = os.getenv("OPENAI_MODEL", "asi1-mini")

    @property
    def available(self) -> bool:
        return bool(self.api_key) and not self.api_key.startswith("sk-your-")

    def _session(self, ticket_id: str) -> Session:
        if ticket_id not in self.sessions:
            self.sessions[ticket_id] = Session()
        return self.sessions[ticket_id]

    async def _worker(self, session: Session) -> Dict[str, Any]:
        state = (f"[STATE] verified facts: {sorted(session.facts) or 'none'}; "
                 f"order in session: {session.order or 'none'}; "
                 f"customer-provided context: {session.context or 'none'}")
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages += session.messages[-24:]
        messages.append({"role": "user", "content": state + "\nPropose your next tool call as JSON."})
        try:
            async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
                resp = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={"model": self.model, "messages": messages,
                          "max_tokens": 400, "temperature": 0.2},
                )
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
        except Exception as e:
            raise AgentUnavailable(f"LLM call failed: {e}") from e
        proposal = _parse_proposal(content)
        if proposal is None:
            raise ValueError(f"unparseable worker output: {content[:200]}")
        return proposal

    async def run_turn(self, ticket_id: str, user_id: str, transcript: str,
                       context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        session = self._session(ticket_id)
        if context:
            session.context.update(context)

        conversation_id = get_or_create_conversation(ticket_id, user_id, channel="whatsapp")

        # Persistent memory: hydrate prior conversation on first turn after restart.
        hydrated = 0
        if not session.messages:
            for m in get_conversation_history(conversation_id, limit=12):
                if m["role"] in ("user", "assistant"):
                    session.messages.append({"role": m["role"], "content": m["content"]})
                    hydrated += 1
        # NOTE: facts are deliberately NOT hydrated — identity/policy checks must be
        # re-verified fresh in each live session. Memory of words, not of trust.

        save_message(conversation_id, "user", transcript, metadata={"context": context})
        session.messages.append({"role": "user", "content": transcript})
        trace: List[str] = [f"mode: agent ({self.model}), manager: {self.manager.backend}"]
        if hydrated:
            trace.append(f"memory: hydrated {hydrated} prior messages from db")
        parse_failures = 0

        for step in range(1, MAX_STEPS + 1):
            try:
                proposal = await self._worker(session)
            except ValueError as e:
                parse_failures += 1
                trace.append(f"step {step}: worker output invalid ({e})")
                if parse_failures >= 2:
                    raise AgentUnavailable("worker produced invalid output twice")
                session.messages.append({"role": "user", "content": "[MANAGER] Your last output was not valid JSON. Respond with ONE raw JSON object."})
                continue

            tool, args = proposal["tool"], proposal.get("args", {})
            trace.append(f"step {step}: worker proposed {tool} {json.dumps(args)[:120]}")
            session.messages.append({"role": "assistant", "content": json.dumps(proposal)})

            verdict = self.manager.check(tool, session.facts)
            trace.extend(verdict["trace"])
            save_action(conversation_id, "tool_call", tool_name=tool, arguments=args,
                        hyperon_trace=verdict["trace"], approved=verdict["approved"])

            if not verdict["approved"]:
                session.messages.append({"role": "user", "content": f"[MANAGER] REJECTED {tool}: {verdict['reason']}"})
                continue

            if tool == "reply":
                text = str(args.get("text", "")).strip() or "How can I help you further?"
                session.messages.append({"role": "assistant", "content": text})
                action = "resolve" if session.completed_action else "continue"
                trace.append(f"terminal: reply -> {action}")
                save_message(conversation_id, "assistant", text,
                             metadata={"action": action, "trace": trace})
                return {"reply": text, "action": action, "confidence": 0.95, "trace": trace}

            if tool == "escalate_to_human":
                reason = str(args.get("reason", "")).strip()
                text = "I'll connect you with a human agent right away."
                if reason:
                    text += f" ({reason})"
                session.messages.append({"role": "assistant", "content": text})
                trace.append("terminal: escalate_to_human -> escalate")
                ticket_ref = create_ticket(f"TKT-{conversation_id:06d}", conversation_id,
                                           summary=reason or transcript[:100],
                                           status="open", priority="high")
                save_message(conversation_id, "assistant", text,
                             metadata={"action": "escalate", "ticket_id": ticket_ref, "trace": trace})
                return {"reply": text, "action": "escalate", "confidence": 0.95,
                        "trace": trace, "ticket_id": ticket_ref}

            result = execute_tool(tool, args, session)
            trace.append(f"tool {tool}: {'ok' if result['ok'] else 'failed'}"
                         + (f", facts+{result['facts_added']}" if result["facts_added"] else ""))
            session.messages.append({"role": "user", "content": f"[TOOL_RESULT {tool}] {json.dumps(result['result'])[:600]}"})
            save_action(conversation_id, "tool_result", tool_name=tool,
                        result=result["result"], approved=True)

        raise AgentUnavailable(f"no terminal action within {MAX_STEPS} steps")


_agent: Optional[SupportAgent] = None
_lock = threading.Lock()


def get_agent() -> Optional[SupportAgent]:
    global _agent
    with _lock:
        if _agent is None:
            _agent = SupportAgent()
        return _agent if _agent.available else None