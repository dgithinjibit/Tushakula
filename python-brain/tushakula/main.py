"""Main FastAPI application for the Python brain."""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from tushakula.api.routes import router as api_router
from tushakula.policy.metta_engine import MeTTaPolicyEngine
from tushakula.api.analytics import router as analytics_router
from tushakula.api.voice import router as voice_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize resources on startup and cleanup on shutdown."""
    app.state.policy_engine = MeTTaPolicyEngine()
    app.state.policy_engine.load_default_policies()

    print("✓ Policy engine initialized")
    print(f"✓ Loaded {len(app.state.policy_engine.get_loaded_policies())} policies")

    yield

    print("✓ Shutting down Python brain")


app = FastAPI(
    title="Tushakula Python Brain",
    description="Policy engine for voice agent",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api")
app.include_router(analytics_router, prefix="/api")
app.include_router(voice_router, prefix="/api")

# Test/demo UI — served from the same origin, no CORS needed.
app.mount("/ui", StaticFiles(directory=Path(__file__).parent / "static", html=True), name="ui")


@app.get("/")
async def root():
    """Health check endpoint."""
    return {"status": "ok", "service": "tushakula-brain", "ui": "/ui"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)