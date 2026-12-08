"""API routes: agent loop first, symbolic router as fallback.

WhatsApp path is production-shaped:
- stable per-customer sessions (memory across messages)
- instant webhook ack + background processing (no Twilio 15s timeout)
- MessageSid dedup (webhook retries can't double-process)
- replies + human-handoff alerts sent via Twilio REST API
"""
import os
from collections import OrderedDict
from typing import Any, Dict, Optional
from xml.sax.saxutils import escape

import httpx
from fastapi import APIRouter, BackgroundTasks, Form, HTTPException, Request, Response
from pydantic import BaseModel

from tushakula.agent import AgentUnavailable, get_agent

router = APIRouter()

TWILIO_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM = os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+17372508034")
ALERT_TO = os.getenv("SUPPORT_ALERT_TO", "")  # e.g. whatsapp:+2547XXXXXXXX

_EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response/>'
_seen_sids: "OrderedDict[str, bool]" = OrderedDict()


def _first_seen(sid: str) -> bool:
    if sid in _seen_sids:
        return False
    _seen_sids[sid] = True
    while len(_seen_sids) > 1000:
        _seen_sids.popitem(last=False)
    return True


def _ticket_for(from_: str) -> str:
    digits = "".join(ch for ch in from_ if ch.isdigit())
    return f"WA-{digits[-12:]}"


async def _send_whatsapp(to: str, body: str, from_: str) -> None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_SID}/Messages.json",
            auth=(TWILIO_SID, TWILIO_TOKEN),
            data={"From": from_, "To": to, "Body": body},
        )
        resp.raise_for_status()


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


async def _process_message(policy_engine, from_: str, to: str, body: str) -> None:
    """Runs AFTER the webhook is acknowledged; delivers reply via REST."""
    ticket_id = _ticket_for(from_)
    sender = to or TWILIO_FROM
    try:
        result = await _run_brain(policy_engine, ticket_id, from_, body)
        await _send_whatsapp(from_, result["reply"], sender)
        if result.get("action") == "escalate" and ALERT_TO:
            alert = (
                f"🚨 Tushakula handoff {result.get('ticket_id') or ''}\n"
                f"Customer: {from_}\n"
                f"Last message: {body[:200]}\n"
                f"Agent said: {result['reply'][:300]}"
            )
            try:
                await _send_whatsapp(ALERT_TO, alert, sender)
            except Exception:
                pass  # alert failure must never break the customer reply
    except Exception as e:
        print(f"[whatsapp] processing failed for {from_}: {e}")
        try:
            await _send_whatsapp(
                from_,
                "Sorry — I hit a technical issue. A human will follow up shortly.",
                sender,
            )
        except Exception:
            pass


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
    return TurnResponse(
        reply=result.reply,
        action=result.decision.value,
        confidence=0.9,
        trace=trace,
    )


@router.post("/turn", response_model=TurnResponse)
async def evaluate_turn(request: Request, turn_req: TurnRequest):
    """Evaluate a turn (used by web UI and Rust voice core)."""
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
            session.facts.update(
                {
                    "order_verified",
                    "under_cap",
                    "within_window" if days <= window else "outside_window",
                }
            )
        try:
            result = await agent.run_turn(
                turn_req.ticket_id, turn_req.user_id, turn_req.transcript, context
            )
            return TurnResponse(**{k: result[k] for k in ("reply", "action", "confidence", "trace")})
        except AgentUnavailable as e:
            return _router_turn(
                policy_engine, turn_req,
                note=f"agent unavailable ({e}) -> symbolic router fallback",
            )

    return _router_turn(policy_engine, turn_req, note="mode: router (no ASI_ONE_API_KEY set)")


@router.post("/whatsapp")
async def whatsapp_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    From: str = Form(...),
    Body: str = Form(...),
    MessageSid: str = Form(...),
    To: str = Form(""),
):
    """Twilio WhatsApp webhook: ack instantly, process in background."""
    policy_engine = request.app.state.policy_engine
    if not policy_engine:
        raise HTTPException(status_code=503, detail="Policy engine not initialized")

    # Idempotency: Twilio retries must not double-process (e.g. double refunds).
    if not _first_seen(MessageSid):
        return Response(content=_EMPTY_TWIML, media_type="application/xml")

    if TWILIO_SID and TWILIO_TOKEN:
        background_tasks.add_task(_process_message, policy_engine, From, To, Body)
        return Response(content=_EMPTY_TWIML, media_type="application/xml")

    # Fallback (no Twilio creds yet): synchronous TwiML, stable session.
    result = await _run_brain(policy_engine, _ticket_for(From), From, Body)
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Message>{escape(result['reply'])}</Message></Response>"
    )
    return Response(content=twiml, media_type="application/xml")


@router.get("/policies")
async def list_policies(request: Request):
    policy_engine = request.app.state.policy_engine
    if not policy_engine:
        raise HTTPException(status_code=503, detail="Policy engine not initialized")
    return {
        "count": len(policy_engine.get_loaded_policies()),
        "policies": policy_engine.get_loaded_policies(),
    }


@router.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "tushakula-brain",
        "version": "0.3.0",
        "mode": "agent" if get_agent() else "router",
        "whatsapp": "async-rest" if (TWILIO_SID and TWILIO_TOKEN) else "sync-twiml",
    }