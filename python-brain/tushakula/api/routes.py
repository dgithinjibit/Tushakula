"""API routes v0.5.1: TwiML delivery (trial-safe) + CSAT + rate limiting.

Keeps: stable per-customer sessions, MessageSid dedup, outbox for slow replies,
escalation tickets, post-resolution CSAT capture, per-number rate limit.
NEW: ticket IDs are TU-<phone> — shared with the voice channel, so a customer
can text on WhatsApp and call by phone with one continuous memory.
"""
import asyncio
import os
import time
from collections import OrderedDict, deque
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

import httpx
from fastapi import APIRouter, Form, HTTPException, Request, Response
from pydantic import BaseModel

from tushakula.agent import AgentUnavailable, get_agent
from tushakula.ratings import save_rating, csat_summary

router = APIRouter()

TWILIO_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
ALERT_TO = os.getenv("SUPPORT_ALERT_TO", "")
WEBHOOK_BUDGET = 12.0

_seen_sids: "OrderedDict[str, bool]" = OrderedDict()
_outbox: Dict[str, List[str]] = {}
_awaiting_rating: Dict[str, bool] = {}
_rate: Dict[str, deque] = {}
RATE_MAX, RATE_WINDOW = 8, 60.0  # max 8 messages / minute / number


def _first_seen(sid: str) -> bool:
    if sid in _seen_sids:
        return False
    _seen_sids[sid] = True
    while len(_seen_sids) > 1000:
        _seen_sids.popitem(last=False)
    return True


def _rate_ok(from_: str) -> bool:
    now = time.monotonic()
    q = _rate.setdefault(from_, deque())
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_MAX:
        return False
    q.append(now)
    return True


def _ticket_for(from_: str) -> str:
    """Channel-neutral ID: WhatsApp 'whatsapp:+2547...' and voice '+2547...'
    both reduce to the same digits -> same session, same memory."""
    digits = "".join(ch for ch in from_ if ch.isdigit())
    return f"TU-{digits[-12:]}"


def _twiml(messages: List[str]) -> Response:
    body = "".join(f"<Message>{escape(m)}</Message>" for m in messages[:3])
    return Response(
        content=f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>',
        media_type="application/xml",
    )


async def _send_alert(body: str) -> None:
    if not (TWILIO_SID and TWILIO_TOKEN and ALERT_TO):
        return
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_SID}/Messages.json",
                auth=(TWILIO_SID, TWILIO_TOKEN),
                data={"From": "whatsapp:+14155238886", "To": ALERT_TO, "Body": body},
            )
            if resp.status_code >= 400:
                print(f"[alert] Twilio {resp.status_code}: {resp.text[:200]}")
    except Exception as e:
        print(f"[alert] failed: {e}")


async def _run_brain(policy_engine, ticket_id: str, user_id: str, body: str) -> Dict[str, Any]:
    agent = get_agent()
    if agent is not None:
        if body.strip().lower() in {"reset", "start over", "new ticket"}:
            agent.sessions.pop(ticket_id, None)
            return {"reply": "Fresh start! How can I help you today?", "action": "continue"}
        try:
            return await agent.run_turn(ticket_id, user_id, body, context={})
        except AgentUnavailable:
            pass
    result = policy_engine.evaluate(body)
    return {"reply": result.reply, "action": result.decision.value}


class TurnRequest(BaseModel):
    ticket_id: str
    user_id: str
    transcript: str
    turn_index: int = 0
    context: Optional[Dict[str, Any]] = None


class TurnResponse(BaseModel):
    reply: str
    action: str
    confidence: float
    trace: list[str] = []


def _router_turn(policy_engine, turn_req: TurnRequest, note: Optional[str] = None) -> TurnResponse:
    if turn_req.context:
        policy_engine.set_context(**turn_req.context)
    result = policy_engine.evaluate(turn_req.transcript)
    trace = ([note] if note else []) + result.trace
    return TurnResponse(reply=result.reply, action=result.decision.value, confidence=0.9, trace=trace)


@router.post("/turn", response_model=TurnResponse)
async def evaluate_turn(request: Request, turn_req: TurnRequest):
    policy_engine = request.app.state.policy_engine
    if not policy_engine:
        raise HTTPException(status_code=503, detail="Policy engine not initialized")
    agent = get_agent()
    if agent is not None:
        context = dict(turn_req.context or {})
        session = agent._session(turn_req.ticket_id)
        if "days_since_purchase" in context:
            days = int(context["days_since_purchase"])
            window = int(context.get("refund_window_days", 30))
            session.facts.update({
                "order_verified", "under_cap",
                "within_window" if days <= window else "outside_window",
            })
        try:
            result = await agent.run_turn(turn_req.ticket_id, turn_req.user_id, turn_req.transcript, context)
            return TurnResponse(**{k: result[k] for k in ("reply", "action", "confidence", "trace")})
        except AgentUnavailable as e:
            return _router_turn(policy_engine, turn_req, note=f"agent unavailable ({e}) -> symbolic router fallback")
    return _router_turn(policy_engine, turn_req, note="mode: router (no ASI_ONE_API_KEY set)")


@router.post("/whatsapp")
async def whatsapp_webhook(
    request: Request,
    From: str = Form(...),
    Body: str = Form(...),
    MessageSid: str = Form(...),
    To: str = Form(""),
):
    policy_engine = request.app.state.policy_engine
    if not policy_engine:
        raise HTTPException(status_code=503, detail="Policy engine not initialized")

    if not _first_seen(MessageSid):
        return _twiml([])

    # CSAT capture: a bare 1-5 right after a resolution is a rating, not a query.
    stripped = Body.strip()
    if _awaiting_rating.pop(From, False) and stripped in {"1", "2", "3", "4", "5"}:
        save_rating(_ticket_for(From), int(stripped))
        return _twiml(["Asante! Thanks for the feedback — it helps me improve. 🙏"])

    if not _rate_ok(From):
        return _twiml(["You're sending messages a bit fast — give me a few seconds and try again. 🙏"])

    replies: List[str] = _outbox.pop(From, [])
    ticket_id = _ticket_for(From)
    task = asyncio.create_task(_run_brain(policy_engine, ticket_id, From, Body))

    try:
        result = await asyncio.wait_for(asyncio.shield(task), timeout=WEBHOOK_BUDGET)
    except asyncio.TimeoutError:
        def _stash(t: asyncio.Task) -> None:
            try:
                _outbox.setdefault(From, []).append(t.result()["reply"])
            except Exception:
                _outbox.setdefault(From, []).append(
                    "Sorry — I hit a technical issue. A human will follow up shortly.")
        task.add_done_callback(_stash)
        replies.append("One moment — I'm checking that for you. Send any message (e.g. 'status') in a few seconds and I'll have your answer.")
        return _twiml(replies)
    except Exception as e:
        print(f"[whatsapp] processing failed for {From}: {e}")
        replies.append("Sorry — I hit a technical issue. A human will follow up shortly.")
        return _twiml(replies)

    reply = result["reply"]
    if result.get("action") == "escalate":
        if result.get("ticket_id"):
            reply += f" Your reference: {result['ticket_id']}."
        asyncio.create_task(_send_alert(
            f"🚨 Tushakula handoff {result.get('ticket_id') or ''}\nCustomer: {From}\nMessage: {Body[:200]}"))
    replies.append(reply)
    if result.get("action") == "resolve":
        _awaiting_rating[From] = True
        replies.append("How did I do? Reply 1-5 ⭐ (5 = great)")
    return _twiml(replies)


@router.get("/csat")
async def get_csat():
    return csat_summary()


@router.get("/policies")
async def list_policies(request: Request):
    policy_engine = request.app.state.policy_engine
    if not policy_engine:
        raise HTTPException(status_code=503, detail="Policy engine not initialized")
    return {"count": len(policy_engine.get_loaded_policies()), "policies": policy_engine.get_loaded_policies()}


@router.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "tushakula-brain",
        "version": "0.5.1",
        "mode": "agent" if get_agent() else "router",
        "whatsapp": "twiml-sync+outbox (trial-safe)",
        "features": ["identity-gate", "multi-domain-tools", "persistent-memory",
                     "multilingual", "csat", "rate-limit", "cross-channel-memory"],
    }