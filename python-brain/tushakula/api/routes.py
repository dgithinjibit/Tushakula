"""API routes for the Python brain."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel

router = APIRouter()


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


@router.post("/turn", response_model=TurnResponse)
async def evaluate_turn(request: Request, turn_req: TurnRequest):
    policy_engine = request.app.state.policy_engine
    if not policy_engine:
        raise HTTPException(status_code=503, detail="Policy engine not initialized")

    if turn_req.context:
        policy_engine.set_context(**turn_req.context)

    result = policy_engine.evaluate(turn_req.transcript)

    return TurnResponse(
        reply=result.reply,
        action=result.decision.value,
        confidence=0.9,
        trace=result.trace,
    )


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
    return {"status": "healthy", "service": "tushakula-brain", "version": "0.1.0"}