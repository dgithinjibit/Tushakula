"""Voice channel: Twilio ConversationRelay <-> Omega loop.

Phone -> Twilio -> POST /api/voice (TwiML) -> wss /api/ws/voice -> run_turn -> TTS.
Escalation -> WS 'end' + handoffData -> /api/voice/ended -> <Dial> warm transfer
with a whispered summary to the human agent.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, Dict
from xml.sax.saxutils import escape

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from tushakula.agent import AgentUnavailable, get_agent

router = APIRouter()

PUBLIC_BASE_URL = os.getenv(
    "PUBLIC_BASE_URL",
    "https://microcosmical-nonlugubriously-xiomara.ngrok-free.dev",
).rstrip("/")
HUMAN_AGENT_NUMBER = os.getenv("HUMAN_AGENT_NUMBER", "")   # e.g. +254710825792 (must be Twilio-verified on trial)
TWILIO_VOICE_FROM = os.getenv("TWILIO_VOICE_FROM", "+17372508034")
VOICE_TURN_TIMEOUT = 60.0
FILLER_AFTER = 2.5  # seconds of thinking before we say "one moment"

_handoffs: Dict[str, Dict[str, Any]] = {}


def _ticket_for(caller: str) -> str:
    digits = "".join(ch for ch in caller if ch.isdigit())
    return f"TU-{digits[-12:] or 'anonymous'}"


def _spoken(text: str) -> str:
    """Make reply text sound natural over TTS."""
    t = re.sub(r"\$(\d+)\.(\d{2})", r"\1 dollars and \2 cents", text)
    t = re.sub(r"\$(\d+)", r"\1 dollars", t)
    t = t.replace("ORD-", "order ").replace("SUB-", "subscription ").replace("TKT-", "ticket ")
    t = re.sub(r"RF-([A-Z0-9]{8})",
               lambda m: "refund reference " + " ".join(m.group(1)), t)
    t = re.sub(r"[*_`#>]", "", t)
    t = t.encode("ascii", "ignore").decode()  # drop emojis for TTS
    return re.sub(r"\s+", " ", t).strip()[:480]


def _xml(body: str) -> Response:
    return Response(content=f'<?xml version="1.0" encoding="UTF-8"?>{body}',
                    media_type="application/xml")


@router.api_route("/voice", methods=["GET", "POST"])
async def voice_entry(request: Request):
    """Twilio voice webhook: hand the call to ConversationRelay."""
    wss = PUBLIC_BASE_URL.replace("https://", "wss://").replace("http://", "ws://")
    greeting = ("Welcome to Tushakula support. I can help with refunds, orders, "
                "and subscriptions. How can I help you today?")
    body = (
        f'<Response><Connect action="{PUBLIC_BASE_URL}/api/voice/ended">'
        f'<ConversationRelay url="{wss}/api/ws/voice" '
        f'welcomeGreeting="{escape(greeting)}" '
        f'language="en-US" ttsProvider="ElevenLabs" transcriptionProvider="Deepgram" '
        f'interruptible="any" '
        f'hints="Tushakula,refund,subscription,order" />'
        f'</Connect></Response>'
    )
    return _xml(body)


@router.api_route("/voice/ended", methods=["GET", "POST"])
async def voice_ended(request: Request):
    """Fires when the ConversationRelay session ends. Warm-transfer on handoff."""
    form = await request.form()
    call_sid = str(form.get("CallSid", ""))
    raw = str(form.get("HandoffData", "") or "")
    data: Dict[str, Any] = {}
    if raw:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = {"reason": raw}

    if data and HUMAN_AGENT_NUMBER:
        _handoffs[call_sid] = data
        whisper = escape(f"{PUBLIC_BASE_URL}/api/voice/whisper?call_sid={call_sid}")
        body = (
            "<Response><Say>Please hold while I connect you with a human colleague.</Say>"
            f'<Dial callerId="{TWILIO_VOICE_FROM}" timeout="25">'
            f'<Number url="{whisper}">{HUMAN_AGENT_NUMBER}</Number>'
            "</Dial>"
            "<Say>Sorry, no one is available right now. We will call you back shortly. Goodbye.</Say>"
            "</Response>"
        )
    elif data:
        body = ("<Response><Say>Our human team has been notified and will call you back "
                "shortly. Thank you for calling Tushakula. Goodbye.</Say></Response>")
    else:
        body = "<Response><Say>Thank you for calling Tushakula. Goodbye.</Say></Response>"
    return _xml(body)


@router.api_route("/voice/whisper", methods=["GET", "POST"])
async def voice_whisper(request: Request):
    """Played privately to the human agent before the caller is bridged in."""
    data = _handoffs.get(request.query_params.get("call_sid", ""), {})
    summary = _spoken(str(data.get("summary") or data.get("reason") or "Customer needs assistance."))
    msg = (f"Warm transfer from the Tushakula AI assistant. "
           f"Caller {data.get('caller', 'unknown')}. {summary} Connecting now.")
    return _xml(f"<Response><Say>{escape(msg)}</Say></Response>")


async def _say(ws: WebSocket, text: str, last: bool = True) -> None:
    await ws.send_text(json.dumps({"type": "text", "token": text,
                                   "last": last, "interruptible": True}))


async def _handle_turn(ws: WebSocket, policy_engine, ticket: str, caller: str, text: str) -> None:
    agent = get_agent()
    result = None
    if agent is not None:
        task = asyncio.create_task(
            agent.run_turn(ticket, caller, text, context={"channel": "voice"}))
        done, _ = await asyncio.wait({task}, timeout=FILLER_AFTER)
        if not done:
            await _say(ws, "One moment, let me check that for you. ", last=False)
        try:
            result = await asyncio.wait_for(asyncio.shield(task), timeout=VOICE_TURN_TIMEOUT)
        except AgentUnavailable:
            result = None
        except asyncio.TimeoutError:
            result = {"reply": "Sorry, that is taking longer than expected. Could you try again?",
                      "action": "continue"}
        except Exception as e:
            print(f"[voice] turn failed: {e}")
            result = None
    if result is None:
        r = policy_engine.evaluate(text)
        result = {"reply": r.reply, "action": r.decision.value}

    reply = _spoken(result["reply"])
    if result.get("action") == "escalate":
        await _say(ws, reply + " Please hold while I connect you.", last=True)
        await ws.send_text(json.dumps({
            "type": "end",
            "handoffData": json.dumps({
                "reason": reply[:200],
                "summary": f"Customer said: {text[:120]}. Agent said: {reply[:160]}",
                "caller": caller,
                "ticket_id": result.get("ticket_id", ""),
            }),
        }))
    else:
        await _say(ws, reply, last=True)


@router.websocket("/ws/voice")
async def voice_ws(ws: WebSocket):
    await ws.accept()
    policy_engine = ws.app.state.policy_engine
    ticket, caller = "TU-anonymous", "unknown"
    print("[voice] websocket connected")
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            mtype = msg.get("type")
            if mtype == "setup":
                caller = str(msg.get("from", "unknown"))
                ticket = _ticket_for(caller)
                print(f"[voice] setup call={msg.get('callSid')} caller={caller}")
            elif mtype == "prompt" and msg.get("last"):
                text = str(msg.get("voicePrompt", "")).strip()
                if text:
                    print(f"[voice] caller: {text}")
                    await _handle_turn(ws, policy_engine, ticket, caller, text)
            elif mtype == "error":
                print(f"[voice] relay error: {msg}")
            # 'interrupt' needs no action: Twilio already stopped playback.
    except WebSocketDisconnect:
        print(f"[voice] disconnected {caller}")
    except Exception as e:
        print(f"[voice] ws failure: {e}")