"""MeTTa symbolic reasoning engine for Tushakula.

Backend 1: official OpenCog Hyperon interpreter (inside Docker).
Backend 2: pure-Python MeTTa subset (unification + backtracking).
Both run the same two-hop chain over the same policy facts.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from hyperon import MeTTa, E, S
    HYPERON_AVAILABLE = True
except ImportError:
    HYPERON_AVAILABLE = False
    MeTTa = None  # type: ignore


def call_llm(prompt: str, system_prompt: str = "") -> str:
    """LLM fallback when no policy rule matches. Mocked in tests."""
    default = "I can help you with that. Could you provide more details?"
    api_key = os.getenv("OPENAI_API_KEY") or os.getenv("ASI_ONE_API_KEY")
    if not api_key:
        return default
    try:
        import httpx
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        resp = httpx.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                "messages": [
                    {"role": "system", "content": system_prompt or "You are Tushakula, a helpful voice support agent. Keep replies under 40 words."},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 120,
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"]
    except Exception:
        return default


class PolicyDecision(str, Enum):
    CONTINUE = "continue"
    ESCALATE = "escalate"
    RESOLVE = "resolve"
    BLOCK = "block"


@dataclass
class PolicyResult:
    decision: PolicyDecision
    reply: str
    trace: List[str] = field(default_factory=list)


PolicyTrace = PolicyResult


# ---------------------------------------------------------------------------
# Pure-Python fallback: atoms, unification, backtracking
# ---------------------------------------------------------------------------

@dataclass
class _Atom:
    relation: str
    args: tuple

    def __repr__(self) -> str:
        return f"({self.relation} {' '.join(map(str, self.args))})"


@dataclass
class _Rule:
    name: str
    conditions: list
    decision: str
    priority: int
    reply: str


class _FallbackAtomSpace:
    def __init__(self):
        self._atoms: List[_Atom] = []
        self._rules: List[_Rule] = []

    def assert_atom(self, relation: str, *args: str):
        self._atoms.append(_Atom(relation, tuple(args)))

    def query(self, relation: str, *pattern):
        out = []
        for atom in self._atoms:
            if atom.relation != relation or len(atom.args) != len(pattern):
                continue
            bindings, ok = {}, True
            for real, pat in zip(atom.args, pattern):
                if isinstance(pat, str) and pat.startswith("$"):
                    if pat in bindings and bindings[pat] != real:
                        ok = False
                        break
                    bindings[pat] = real
                elif pat != real:
                    ok = False
                    break
            if ok:
                out.append(atom)
        return out

    def register_rule(self, rule: _Rule):
        self._rules.append(rule)
        self._rules.sort(key=lambda r: r.priority, reverse=True)

    def find_matches(self, rule: _Rule):
        def search(idx, bindings):
            if idx >= len(rule.conditions):
                return [dict(bindings)]
            rel, pat = rule.conditions[idx]
            concrete = tuple(
                bindings.get(p, p) if isinstance(p, str) and p.startswith("$") else p
                for p in pat
            )
            results = []
            for atom in self.query(rel, *concrete):
                new_b, ok = dict(bindings), True
                for real, p in zip(atom.args, concrete):
                    if isinstance(p, str) and p.startswith("$"):
                        if p in new_b and new_b[p] != real:
                            ok = False
                            break
                        new_b[p] = real
                    elif p != real:
                        ok = False
                        break
                if ok:
                    results.extend(search(idx + 1, new_b))
            return results
        return search(0, {})


INTENT_KEYWORDS = {
    "human_request": ["human", "real person", "agent", "representative", "operator", "speak to someone"],
    "accessibility": ["disability", "accessibility", "screen reader", "assistive", "ada", "accommodation"],
    "legal_threat": ["sue", "lawyer", "legal action", "attorney", "court", "lawsuit"],
    "account_deletion": ["delete my account", "close my account", "remove my account", "deactivate account"],
    "refund": ["refund", "money back", "chargeback", "return payment"],
    "greeting": ["hello", "hi", "hey", "good morning", "good afternoon"],
    "thanks": ["thank you", "thanks", "appreciate", "great help", "very helpful"],
}

VALID_ACTIONS = {"continue", "escalate", "resolve", "block"}


class MeTTaPolicyEngine:
    def __init__(self, policy_file: Optional[str] = None):
        self._ticket_counter = 0
        self._context: Dict[str, Any] = {}
        self._fallback = _FallbackAtomSpace()
        self._metta = None
        self._use_hyperon = False
        self._policy_file = Path(policy_file) if policy_file else Path(__file__).parent / "tushakula_policy.metta"
        self.load_default_policies()

    # --- loading ---------------------------------------------------------

    def load_default_policies(self) -> None:
        # Fallback rules ALWAYS loaded, even when Hyperon is active.
        self._fallback = _FallbackAtomSpace()
        rules = [
            _Rule("user_requests_human",
                  [("detected_intent", ("$ticket", "human_request"))],
                  "escalate", 100, "I'll connect you with a human agent right away."),
            _Rule("disability_or_accessibility",
                  [("detected_intent", ("$ticket", "accessibility"))],
                  "escalate", 95, "I'll connect you with our accessibility support team who can provide specialized assistance."),
            _Rule("legal_threat",
                  [("detected_intent", ("$ticket", "legal_threat"))],
                  "escalate", 95, "I understand your concern. Let me connect you with a specialist who can assist you further."),
            _Rule("account_deletion",
                  [("detected_intent", ("$ticket", "account_deletion"))],
                  "escalate", 90, "Account deletion requires verification. I'll connect you with a specialist to process this securely."),
            _Rule("refund_within_window",
                  [("detected_intent", ("$ticket", "refund")),
                   ("refund_window", ("$ticket", "within"))],
                  "resolve", 70, ""),
            _Rule("refund_outside_window",
                  [("detected_intent", ("$ticket", "refund")),
                   ("refund_window", ("$ticket", "outside"))],
                  "escalate", 70, ""),
            _Rule("refund_needs_info",
                  [("detected_intent", ("$ticket", "refund")),
                   ("refund_window", ("$ticket", "unknown"))],
                  "continue", 60, "I can help with your refund request. Could you provide your order number or the date of purchase?"),
            _Rule("greeting_continues",
                  [("detected_intent", ("$ticket", "greeting"))],
                  "continue", 20, "Hello! I'm here to help. What can I assist you with today?"),
            _Rule("thanks_resolves",
                  [("detected_intent", ("$ticket", "thanks"))],
                  "resolve", 10, "You're welcome! Is there anything else I can help you with?"),
        ]
        for r in rules:
            self._fallback.register_rule(r)

        if HYPERON_AVAILABLE:
            try:
                self._metta = MeTTa()
                self._metta.run(self._policy_file.read_text())
                # Probe: only trust Hyperon if the facts are actually queryable.
                probe = self._metta.run('!(match &self (intent_policy human_request $a) $a)')
                if probe and probe[0] and str(probe[0][0]) == "escalate":
                    self._use_hyperon = True
                    print(f"✓ Hyperon MeTTa interpreter initialized (probe passed: {probe})")
                else:
                    print(f"⚠ Hyperon probe failed: {probe} — using fallback")
            except Exception as e:
                print(f"⚠ Hyperon init failed: {e} — using fallback")
                self._metta = None
        else:
            print("✓ Hyperon not available, using pure-Python MeTTa subset")

    def get_loaded_policies(self) -> List[str]:
        return [r.name for r in self._fallback._rules]

    def get_all_atoms(self) -> List[str]:
        return [repr(a) for a in self._fallback._atoms]

    # --- context ---------------------------------------------------------

    def set_context(self, **kwargs: Any) -> None:
        self._context.update(kwargs)

    def get_context(self) -> Dict[str, Any]:
        return dict(self._context)

    def clear_context(self) -> None:
        self._context = {}
        self._ticket_counter = 0
        self.load_default_policies()

    # --- replies ---------------------------------------------------------

    def _refund_reply(self, state: str) -> str:
        if state == "within":
            order_id = self._context.get("order_id")
            if order_id:
                return f"I've processed your refund request for order {order_id}. You should see it within 5-7 business days."
            return "I've processed your refund. It should appear within 5-7 business days."
        if state == "outside":
            days = self._context.get("days_since_purchase", "?")
            window = self._context.get("refund_window_days", 30)
            return f"Your purchase was {days} days ago, which is outside our {window}-day refund window. I'll connect you with a specialist."
        return "I can help with your refund request. Could you provide your order number or the date of purchase?"

    def _reply_for_intent(self, intent: str) -> str:
        replies = {
            "human_request": "I'll connect you with a human agent right away.",
            "accessibility": "I'll connect you with our accessibility support team who can provide specialized assistance.",
            "legal_threat": "I understand your concern. Let me connect you with a specialist who can assist you further.",
            "account_deletion": "Account deletion requires verification. I'll connect you with a specialist to process this securely.",
            "greeting": "Hello! I'm here to help. What can I assist you with today?",
            "thanks": "You're welcome! Is there anything else I can help you with?",
        }
        return replies.get(intent, "Let me help with that.")

    # --- evaluation ------------------------------------------------------

    def evaluate(self, transcript: Optional[str]) -> PolicyResult:
        backend = "hyperon" if self._use_hyperon else "fallback"
        trace: List[str] = [f"backend: {backend}"]

        if not transcript or not transcript.strip():
            trace.append("Empty query received -> CONTINUE")
            return PolicyResult(PolicyDecision.CONTINUE,
                                "I'm here to help. What can I assist you with?", trace)

        self._ticket_counter += 1
        ticket = f"tk-{self._ticket_counter}"
        intent = self._classify_intent(transcript)
        trace.append(f"asserted (detected_intent {ticket} {intent})")
        self._fallback.assert_atom("detected_intent", ticket, intent)
        if self._use_hyperon:
            self._metta.space().add_atom(E(S("detected_intent"), S(ticket), S(intent)))

        refund_state = None
        if intent == "refund":
            days = self._context.get("days_since_purchase")
            window = self._context.get("refund_window_days", 30)
            refund_state = "unknown" if days is None else ("within" if int(days) <= int(window) else "outside")
            trace.append(f"asserted (refund_window {ticket} {refund_state})")
            self._fallback.assert_atom("refund_window", ticket, refund_state)
            if self._use_hyperon:
                self._metta.space().add_atom(E(S("refund_window"), S(ticket), S(refund_state)))

        if self._use_hyperon:
            result = self._evaluate_hyperon(ticket, intent, refund_state, trace)
            if result is not None:
                return result
            trace.append("Hyperon path yielded no valid action -> fallback engine")

        return self._evaluate_fallback(ticket, transcript, trace)

    def _evaluate_hyperon(self, ticket, intent, refund_state, trace) -> Optional[PolicyResult]:
        try:
            if intent == "refund":
                hop1 = self._metta.run(f'!(match &self (refund_window {ticket} $state) $state)')
                if not (hop1 and hop1[0]):
                    return None
                state = str(hop1[0][0])
                trace.append(f"Hyperon match: (refund_window {ticket} {state})")
                hop2 = self._metta.run(f'!(match &self (refund_policy {state} $action) $action)')
                if not (hop2 and hop2[0]):
                    return None
                action = str(hop2[0][0])
                trace.append(f"Hyperon match: (refund_policy {state} {action})")
                reply = self._refund_reply(state)
            else:
                hop1 = self._metta.run(f'!(match &self (detected_intent {ticket} $intent) $intent)')
                if not (hop1 and hop1[0]):
                    return None
                bound = str(hop1[0][0])
                trace.append(f"Hyperon match: (detected_intent {ticket} {bound})")
                hop2 = self._metta.run(f'!(match &self (intent_policy {bound} $action) $action)')
                if not (hop2 and hop2[0]):
                    trace.append(f"no intent_policy fact for '{bound}'")
                    return None
                action = str(hop2[0][0])
                trace.append(f"Hyperon match: (intent_policy {bound} {action})")
                reply = self._reply_for_intent(bound)

            if action not in VALID_ACTIONS:
                trace.append(f"Hyperon returned invalid action '{action}'")
                return None

            trace.append(f"Rule fired via Hyperon: {intent} -> {action}")
            self._metta.space().add_atom(E(S("decision"), S(ticket), S(action)))
            return PolicyResult(PolicyDecision(action), reply, trace)
        except Exception as e:
            trace.append(f"Hyperon query error: {e}")
            return None

    def _evaluate_fallback(self, ticket, transcript, trace) -> PolicyResult:
        for rule in self._fallback._rules:
            matches = self._fallback.find_matches(rule)
            if any(ticket in m.values() for m in matches):
                trace.append(f"Rule '{rule.name}' matched (priority={rule.priority}) -> {rule.decision}")
                self._fallback.assert_atom("decision", ticket, rule.decision)
                reply = rule.reply
                if rule.name == "refund_within_window":
                    reply = self._refund_reply("within")
                elif rule.name == "refund_outside_window":
                    reply = self._refund_reply("outside")
                return PolicyResult(PolicyDecision(rule.decision), reply, trace)
            trace.append(f"Rule '{rule.name}' did not match")

        trace.append("No policy rules matched -> Using LLM fallback")
        try:
            reply = call_llm(transcript, "You are Tushakula, a helpful voice support agent. Keep replies under 40 words.")
        except Exception as exc:
            trace.append(f"LLM fallback failed: {exc}")
            reply = "I can help you with that. Could you provide more details?"
        return PolicyResult(PolicyDecision.CONTINUE, reply, trace)

    def _classify_intent(self, transcript: str) -> str:
        low = transcript.lower()
        for intent, keywords in INTENT_KEYWORDS.items():
            if any(k in low for k in keywords):
                return intent
        return "general"