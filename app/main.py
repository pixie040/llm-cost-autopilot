from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

from fastapi import FastAPI
from pydantic import BaseModel

from starlette.concurrency import run_in_threadpool

from app.analytics import router as analytics_router
from app.config import Settings, get_settings
from app.database import Database
from app.request_repository import GatewayRepository
from app.feedback import router as feedback_router
from app.gateway import router as gateway_router
from app.llm.ollama_gateway import OllamaGateway
from app.llm.registry import ModelRegistry
from app.history import router as history_router


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


def health_check() -> HealthResponse:
    return HealthResponse()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(app.state.gateway_repository.database.initialize)
    yield


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="LLM Cost Autopilot", lifespan=lifespan)
    settings = settings if settings is not None else get_settings()
    app.state.settings = settings
    app.state.model_registry = None
    app.state.ollama_gateway = None
    if settings.gateway_inference_mode == "real":
        url = urlsplit(str(settings.ollama_base_url))
        if (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
                or url.path not in {"", "/"} or url.username is not None
                or url.query or url.fragment or settings.gateway_model_registry is None):
            raise RuntimeError("Real inference requires a local Ollama URL and a model registry")
        try:
            registry = ModelRegistry.model_validate_json(
                settings.gateway_model_registry.read_text(encoding="utf-8-sig")
            )
        except (OSError, ValueError):
            raise RuntimeError("Invalid real gateway model registry") from None
        app.state.model_registry = registry
        app.state.ollama_gateway = OllamaGateway(str(settings.ollama_base_url), registry)
    app.state.gateway_repository = GatewayRepository(
        Database(settings.gateway_database_path),
        store_prompts=settings.gateway_store_prompts,
        store_responses=settings.gateway_store_responses,
    )
    app.get("/health", response_model=HealthResponse)(health_check)
    app.include_router(gateway_router)
    app.include_router(history_router)
    app.include_router(feedback_router)
    app.include_router(analytics_router)
    return app


app = create_app()
