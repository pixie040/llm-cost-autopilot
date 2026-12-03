from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.config import get_settings


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


def health_check() -> HealthResponse:
    return HealthResponse()


def create_app() -> FastAPI:
    app = FastAPI(title="LLM Cost Autopilot")
    app.state.settings = get_settings()
    app.get("/health", response_model=HealthResponse)(health_check)
    return app


app = create_app()
