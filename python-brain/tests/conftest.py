"""Pytest fixtures for Tushakula tests."""
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from tushakula.policy.metta_engine import MeTTaPolicyEngine
from tushakula.api.routes import router


@pytest.fixture
def app() -> FastAPI:
    """Create a FastAPI app with the policy engine initialized."""
    app = FastAPI()
    app.state.policy_engine = MeTTaPolicyEngine()
    app.state.policy_engine.load_default_policies()
    app.include_router(router, prefix="/api")
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncClient:
    """Create an async HTTP client for testing the FastAPI app."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c