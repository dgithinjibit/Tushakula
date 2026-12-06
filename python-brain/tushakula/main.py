"""Tushakula brain entry point."""

from fastapi import FastAPI

from tushakula.api.routes import create_router
from tushakula.config import get_settings
from tushakula.triage.intent import BrainBackend, build_backend


def create_app(backend: BrainBackend | None = None) -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Tushakula Brain", version="0.1.0")
    app.include_router(create_router(backend or build_backend(settings)))
    return app


app = create_app()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("tushakula.main:app", host="0.0.0.0", port=8080, reload=True)