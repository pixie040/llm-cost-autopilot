"""Input contracts and a single sequential Ollama measurement."""
import csv
import hashlib
import json
import time
import unicodedata
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.llm import InferenceError, InferenceTimeout, MalformedResponse, ModelUnavailable, InsufficientMemory
from scripts.smoke_ollama import request_json


def fingerprint(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    version: str = "m05-p-v1"
    models: list[str] = ["qwen2.5:1.5b-instruct", "qwen2.5:3b-instruct"]
    base_url: str = "http://localhost:11434"
    timeout: float = Field(default=180, gt=0)
    keep_alive: int = Field(default=0, ge=0)
    context: int = Field(default=2048, gt=0)
    temperature: float = Field(default=0, ge=0)
    seed: int = 42
    system: str = "Answer the user's request."
    default_budget: int = Field(default=256, gt=0)

    @model_validator(mode="after")
    def check(self):
        url = urlsplit(self.base_url)
        if (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
                or url.username or url.password or url.path.strip("/") or url.query or url.fragment):
            raise ValueError("Expected local Ollama HTTP origin")
        if self.version != "m05-p-v1" or self.default_budget > self.context:
            raise ValueError("Unsupported version or budget exceeds context")
        if len(set(self.models)) != 2 or len(self.models) != 2 or any(not m.strip() for m in self.models):
            raise ValueError("Exactly two different model tags required")
        return self


def prompts(path: Path, cfg: Config) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, strict=True)
        fields = reader.fieldnames or []
        if len(set(fields)) != len(fields) or not {"prompt_id", "prompt", "category"} <= set(fields):
            raise ValueError("Missing or duplicate CSV columns")
        rows, ids, texts = [], set(), set()
        for line, row in enumerate(reader, 2):
            if None in row or None in row.values() or any(not row[k].strip() for k in ("prompt_id","category","prompt")):
                raise ValueError(f"Incomplete CSV row {line}")
            key = normalized(row["prompt"])
            if key in texts or row["prompt_id"].strip() in ids:
                raise ValueError(f"Duplicate prompt or ID at row {line}")
            row["prompt_id"] = row["prompt_id"].strip()
            budget = int(row.get("max_output_tokens") or cfg.default_budget)
            if not 1 <= budget <= cfg.context:
                raise ValueError(f"Invalid output budget at row {line}")
            row["max_output_tokens"] = budget
            ids.add(row["prompt_id"])
            texts.add(key)
            rows.append(row)
        if not rows:
            raise ValueError("Empty input")
        return rows


def generate(client: httpx.Client, row: dict, tag: str, cfg: Config,
             observe: Callable[[], dict]) -> dict:
    options = dict(num_gpu=0, num_ctx=cfg.context, num_predict=row["max_output_tokens"],
                   seed=cfg.seed, temperature=cfg.temperature)
    payload = dict(prompt=row["prompt"], model=tag, system=cfg.system, options=options,
                   stream=False, keep_alive=cfg.keep_alive)
    result = dict(raw_response=None, done=None, finish_reason=None, truncated=None,
                  error_type=None, error_message=None, generation_tokens_per_second=None,
                  options=options, memory_before=observe())
    for key in ("total_duration_ms","load_duration_ms","prompt_eval_duration_ms","eval_duration_ms",
                "prompt_eval_count","eval_count"):
        result[key] = None
    start = time.perf_counter()
    try:
        body = request_json(client, "POST", "/api/generate", payload=payload)
        result["raw_api_response"] = body
        answer, done, reason = body.get("response"), body.get("done"), body.get("done_reason")
        result.update(raw_response=answer, done=done, finish_reason=reason)
        if not isinstance(answer, str) or (done is not None and type(done) is not bool) or body.get("model", tag) != tag:
            raise MalformedResponse("Invalid generation response or unexpected model")
        for key in ("total_duration","load_duration","prompt_eval_duration","eval_duration","prompt_eval_count","eval_count"):
            value = body.get(key)
            if value is not None and (type(value) is not int or value < 0):
                raise MalformedResponse(f"Invalid {key}")
            if key.endswith("duration"):
                result[key+"_ms"] = value / 1e6 if value is not None else None
            else:
                result[key] = value
        if result["eval_count"] is not None and result["eval_duration_ms"]:
            result["generation_tokens_per_second"] = result["eval_count"] * 1000 / result["eval_duration_ms"]
        status = "truncated" if reason == "length" else "completed" if done is True and reason == "stop" else "unknown"
        result.update(status=status, truncated={"truncated":True,"completed":False}.get(status))
    except InferenceError as exc:
        status = {InferenceTimeout:"timeout", ModelUnavailable:"missing_model", MalformedResponse:"invalid_response",
                  InsufficientMemory:"insufficient_memory"}.get(type(exc),"connection_failure" if isinstance(exc.__cause__, httpx.RequestError) else "http_error")
        result.update(status=status, error_type=type(exc).__name__, error_message=str(exc))
        if isinstance(exc.__cause__, json.JSONDecodeError):
            result["raw_http_error"] = exc.__cause__.doc
        if isinstance(exc.__cause__, httpx.HTTPStatusError):
            result["raw_http_error"] = exc.__cause__.response.text
    result["wall_ms"] = (time.perf_counter()-start)*1000
    resident = result["memory_before"].get("resident_tags")
    result["residency_at_start"] = ("unknown" if resident is None else
                                    "resident" if tag in resident else "not_resident")
    result["memory_after"] = observe()
    return result
