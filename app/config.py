from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AnyHttpUrl, Field, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict

ModelName = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    gateway_shadow_pricing_path: Path | None = None
    gateway_inference_mode: Literal["mock", "real"] = "mock"
    gateway_model_registry: Path | None = None
    gateway_database_path: Path = Path("var/gateway.sqlite3")
    gateway_escalation_enabled: bool = False
    gateway_store_feedback_comments: bool = False
    gateway_store_prompts: bool = False
    gateway_store_responses: bool = False
    gateway_classifier_dir: Path | None = None
    gateway_medium_candidate: Literal["small", "strong"] = "strong"

    ollama_base_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    ollama_small_model: ModelName = "qwen2.5:0.5b"
    ollama_strong_model: ModelName = "qwen2.5:1.5b"
    ollama_timeout_seconds: float = Field(default=180, gt=0, allow_inf_nan=False)
    ollama_context_tokens: int = Field(default=2048, gt=0)
    ollama_max_generated_tokens: int = Field(default=256, gt=0)
    ollama_temperature: float = Field(default=0, ge=0, allow_inf_nan=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
