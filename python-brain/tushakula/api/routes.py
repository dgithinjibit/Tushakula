"""HTTP API consumed by the Rust core."""

from fastapi import APIRouter, HTTPException

from tushakula.api.schemas import TurnRequest, TurnResponse
from tushakula.triage.intent import BrainBackend


def create_router(backend: BrainBackend) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.post("/turn", response_model=TurnResponse)
    async def turn(req: TurnRequest) -> TurnResponse:
        if not req.transcript.strip():
            raise HTTPException(
                status_code=422, detail="empty transcript: nothing to triage"
            )
        return await backend.generate(req)

    return router