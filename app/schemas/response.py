from pydantic import BaseModel, Field

from app.config import ModelName


class ModelResponse(BaseModel):
    model: ModelName
    response: str = Field(strict=True)
    input_tokens: int | None = Field(default=None, ge=0, strict=True)
    output_tokens: int | None = Field(default=None, ge=0, strict=True)
    latency_ms: float = Field(ge=0, strict=True, allow_inf_nan=False)
    simulated: bool = Field(default=False, strict=True, frozen=True)


class OllamaResponse(ModelResponse):
    model_digest: str | None = None
    finish_reason: str | None = None
    truncated: bool | None = None
    total_duration_ms: float | None = None
    load_duration_ms: float | None = None
    prompt_eval_duration_ms: float | None = None
    generation_duration_ms: float | None = None
