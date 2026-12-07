from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
import os

# Import existing components
from triage.intent_classifier import classify_intent
from tools.support_tools import attempt_resolution

# Import MeTTa policy engine
from policy.metta_engine import MeTTaPolicyEngine, PolicyTrace

app = FastAPI(title="Tushakula Support Brain")

# Initialize policy engine
policy_engine = MeTTaPolicyEngine(
    policy_file=os.getenv("POLICY_FILE", "policy/tushakula_policy.metta")
)


class TurnRequest(BaseModel):
    ticket_id: str
    user_id: str
    transcript: str
    turn_index: int
    proposed_action: Optional[str] = None


class TurnResponse(BaseModel):
    reply: str
    action: str  # "resolve" | "escalate" | "block" | "continue"
    trace: Dict[str, Any]
    policy_check: Dict[str, Any]


@app.post("/turn", response_model=TurnResponse)
async def handle_turn(req: TurnRequest):
    """
    Handle a support turn with neuro-symbolic policy validation.
    """
    
    # Step 1: Classify intent
    intent, confidence = classify_intent(req.transcript)
    
    # Step 2: Assert ticket state into MeTTa
    policy_engine.assert_ticket_state(req.ticket_id, "open")
    
    # Step 3: Extract and assert ticket properties from context
    # (In production, these would come from a database)
    disability_flag = "disability" in req.transcript.lower() or "accessibility" in req.transcript.lower()
    voice_support = "voice" in req.transcript.lower() or "call" in req.transcript.lower()
    user_requests_human = "human" in req.transcript.lower() or "agent" in req.transcript.lower()
    
    policy_engine.assert_ticket_property(req.ticket_id, "DisabilityFlag", disability_flag)
    policy_engine.assert_ticket_property(req.ticket_id, "VoiceSupportRequired", voice_support)
    policy_engine.assert_ticket_property(req.ticket_id, "UserRequestsHuman", user_requests_human)
    policy_engine.assert_ticket_property(req.ticket_id, "Priority", "normal")
    policy_engine.assert_ticket_property(req.ticket_id, "ResolutionAttempted", 0)
    policy_engine.assert_ticket_property(req.ticket_id, "HumanConfirmed", False)
    
    # Step 4: Determine proposed action
    if req.proposed_action:
        proposed_action = req.proposed_action
    elif intent == "resolution":
        proposed_action = "resolve"
    elif intent == "escalation":
        proposed_action = "escalate"
    else:
        proposed_action = "continue"
    
    # Step 5: Policy check with MeTTa reasoning
    policy_trace = policy_engine.check_policy(
        ticket_id=req.ticket_id,
        proposed_action=proposed_action,
        agent="bot"
    )
    
    # Step 6: Execute decision based on policy
    if policy_trace.decision == "block":
        # Policy violation - cannot proceed
        reply = f"I cannot {proposed_action} this ticket due to policy requirements. {policy_trace.reason}"
        action = "block"
        
    elif policy_trace.decision == "escalate":
        # Policy requires escalation
        reply = "This ticket requires human assistance. Escalating to a support agent."
        action = "escalate"
        
    elif policy_trace.decision == "approve" and proposed_action == "resolve":
        # Attempt resolution
        resolution_result = attempt_resolution(req.ticket_id, req.transcript)
        
        if resolution_result["success"]:
            reply = resolution_result["message"]
            action = "resolve"
            policy_trace.reason += " | Resolution attempted successfully"
        else:
            reply = "I couldn't resolve this issue. Would you like me to escalate to a human agent?"
            action = "continue"
            policy_trace.reason += " | Resolution failed"
            
    elif policy_trace.decision == "approve" and proposed_action == "escalate":
        reply = "Escalating to a human agent now."
        action = "escalate"
        
    else:
        # Continue conversation
        reply = f"I understand you need help with {intent}. Let me assist you."
        action = "continue"
    
    # Step 7: Build complete trace
    complete_trace = {
        "intent": intent,
        "confidence": confidence,
        "proposed_action": proposed_action,
        "policy_decision": policy_trace.decision,
        "rules_triggered": policy_trace.rules_triggered,
        "atoms_evaluated": policy_engine.get_ticket_atoms(req.ticket_id),
        "meTTa_trace": policy_trace.to_dict()
    }
    
    return TurnResponse(
        reply=reply,
        action=action,
        trace=complete_trace,
        policy_check=policy_trace.to_dict()
    )


@app.get("/policy/check/{ticket_id}")
async def check_ticket_policy(ticket_id: str, action: str):
    """
    Manually check if an action is allowed by policy.
    """
    trace = policy_engine.check_policy(ticket_id, action, "bot")
    return {
        "ticket_id": ticket_id,
        "action": action,
        "allowed": trace.decision == "approve",
        "trace": trace.to_dict()
    }


@app.get("/health")
async def health():
    return {"status": "ok", "policy_engine": "loaded"}