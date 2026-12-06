"""Wire contract with the Rust core. Field names must match
rust-core SessionSnapshot / BrainReply exactly."""

from enum import StrEnum

from pydantic import BaseModel, Field


class TurnRequest(BaseModel):
    """One completed caller turn, sent by the Rust gateway."""

    call_sid: str = ""
    from_number: str = ""
    transcript: str = Field(min_length=0)
    lang: str | None = None
    turn_index: int = Field(default=0, ge=0)


class TurnAction(StrEnum):
    REPLY = "reply"
    ESCALATE = "escalate"
    END = "end"


class TurnResponse(BaseModel):
    """What the agent should say + what the gateway should do."""

    reply: str
    action: TurnAction = TurnAction.REPLY
    trace: list[str] = Field(default_factory=list)