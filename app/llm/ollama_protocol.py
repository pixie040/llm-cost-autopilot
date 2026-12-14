"""Shared non-streaming Ollama wire format."""
from pydantic import ValidationError

from app.llm import MalformedResponse
from app.schemas import ModelResponse


def generation_payload(prompt: str, model: str, options: dict[str, int | float], keep_alive: int) -> dict:
    return dict(model=model, prompt=prompt, stream=False, keep_alive=keep_alive, options=options)


def parse_generation(data: dict, latency_ms: float, *, allow_blank: bool = False):
    if data.get("done") is not True:
        raise MalformedResponse("Ollama did not return a completed generation")
    try:
        result = ModelResponse(
            model=data["model"],
            response=data["response"],
            input_tokens=data.get("prompt_eval_count"),
            output_tokens=data.get("eval_count"),
            latency_ms=latency_ms,
        )
    except (KeyError, ValidationError) as exc:
        raise MalformedResponse("Ollama returned invalid generation fields") from exc
    if any(value is not None and value > 2**63 - 1 for value in (result.input_tokens, result.output_tokens)):
        raise MalformedResponse("Ollama returned token counts outside the storage range")
    if not allow_blank and not result.response.strip():
        raise MalformedResponse("Ollama returned a blank generation")
    timings = {}
    for field in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
        duration = data.get(field)
        if duration is not None and (type(duration) is not int or not 0 <= duration <= 2**63 - 1):
            raise MalformedResponse(f"Ollama returned invalid {field}")
        timings[field] = duration / 1_000_000 if duration is not None else None
    return result, timings
