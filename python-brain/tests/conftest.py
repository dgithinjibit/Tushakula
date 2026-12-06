import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from tushakula.api.routes import create_router
from tushakula.triage.intent import MockBrain


@pytest.fixture
def mock_app() -> FastAPI:
    app = FastAPI()
    app.include_router(create_router(MockBrain()))
    return app


@pytest.fixture
async def client(mock_app: FastAPI) -> AsyncClient:
    transport = ASGITransport(app=mock_app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c