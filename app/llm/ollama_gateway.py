"""Async, non-streaming Ollama generation with exact-tag inventory checks."""
import asyncio
import re
from time import perf_counter

import httpx

from app.llm import InferenceError, InferenceTimeout, InsufficientMemory, MalformedResponse, ModelUnavailable
from app.llm.ollama_protocol import generation_payload, parse_generation
from app.llm.registry import ModelRegistry
from app.schemas.response import OllamaResponse


async def request_json(client: httpx.AsyncClient, method: str, path: str, **kwargs) -> dict:
    try:
        response = await client.request(method, path, **kwargs)
        response.raise_for_status()
    except httpx.TimeoutException as exc:
        raise InferenceTimeout("Ollama timed out") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if path == "/api/generate":
            if status == 404:
                raise ModelUnavailable("Configured Ollama model unavailable") from exc
            if status == 507 or ("memory" in exc.response.text.lower() and
                                 any(word in exc.response.text.lower() for word in ("out of", "insufficient", "require", "allocat"))):
                raise InsufficientMemory("Ollama ran out of resources") from exc
        raise InferenceError("Ollama rejected the operation") from exc
    except httpx.RequestError as exc:
        raise ModelUnavailable("Local Ollama unavailable") from exc
    try:
        data = response.json()
    except ValueError as exc:
        raise MalformedResponse("Invalid Ollama JSON") from exc
    if not isinstance(data, dict) or "error" in data:
        raise MalformedResponse("Unexpected Ollama response")
    return data


def installed_digest(data: dict, model: str) -> str | None:
    inventory = data.get("models")
    if not isinstance(inventory, list) or any(not isinstance(row, dict) for row in inventory):
        raise MalformedResponse("Invalid Ollama inventory")
    matching = [row for row in inventory if row.get("name") == model or row.get("model") == model]
    if not matching:
        raise ModelUnavailable("Exact configured tag is missing")
    if len(matching) != 1:
        raise MalformedResponse("Ambiguous installed model")
    entry = matching[0]
    if any(entry.get(key) not in (None, model) for key in ("name", "model")):
        raise MalformedResponse("Conflicting model names in inventory")
    digest = entry.get("digest")
    if digest is None:
        return None
    if not isinstance(digest, str) or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", digest):
        raise MalformedResponse("Invalid installed model digest")
    return digest.removeprefix("sha256:")


class OllamaGateway:
    def __init__(self, base_url: str, registry: ModelRegistry, *, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url
        self.models = {entry.tag: entry for entry in registry.models if entry.enabled}
        self.slot = asyncio.Semaphore(1)
        self.transport = transport

    async def generate(self, prompt: str, model: str) -> OllamaResponse:
        entry = self.models.get(model)
        if entry is None:
            raise ModelUnavailable("Configured model unavailable")
        try:
            async with asyncio.timeout(entry.timeout_seconds):
                async with self.slot, httpx.AsyncClient(
                    base_url=self.base_url, trust_env=False, transport=self.transport,
                    timeout=httpx.Timeout(entry.timeout_seconds, connect=min(5, entry.timeout_seconds)),
                ) as client:
                    digest = installed_digest(await request_json(client, "GET", "/api/tags"), model)
                    if entry.expected_digest is not None and digest != entry.expected_digest.removeprefix("sha256:"):
                        raise ModelUnavailable("Configured digest does not match inventory")
                    options = dict(num_ctx=entry.context_tokens, num_predict=entry.output_tokens,
                                   temperature=entry.temperature)
                    if entry.cpu_only:
                        options["num_gpu"] = 0
                    started = perf_counter()
                    data = await request_json(client, "POST", "/api/generate",
                                              json=generation_payload(prompt, model, options, entry.keep_alive))
                    result, timings = parse_generation(data, (perf_counter() - started) * 1000, allow_blank=True)
                    if data.get("model") != model:
                        raise MalformedResponse("Generation tag does not match the request")
                    if digest is not None:
                        after = installed_digest(await request_json(client, "GET", "/api/tags"), model)
                        if after != digest:
                            raise ModelUnavailable("Model digest changed during generation")
                    reason = data.get("done_reason")
                    if reason is not None and (not isinstance(reason, str) or not reason.strip() or len(reason) > 64):
                        raise MalformedResponse("Invalid finish reason")
                    return OllamaResponse(
                        **result.model_dump(), model_digest=digest, finish_reason=reason,
                        truncated=True if reason == "length" else False if reason == "stop" else None,
                        total_duration_ms=timings["total_duration"], load_duration_ms=timings["load_duration"],
                        prompt_eval_duration_ms=timings["prompt_eval_duration"], generation_duration_ms=timings["eval_duration"],
                    )
        except TimeoutError as exc:
            raise InferenceTimeout("Ollama time budget exhausted") from exc
