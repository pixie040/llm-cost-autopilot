from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from starlette.concurrency import run_in_threadpool

from app.analytics import router as analytics_router
from app.config import Settings, get_settings
from app.database import Database
from app.request_repository import GatewayRepository
from app.feedback import router as feedback_router
from app.gateway import router as gateway_router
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
