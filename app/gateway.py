"""Gateway orchestration and replaceable prompt-to-route policy."""
import asyncio
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal, Protocol
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.answer_validation import AnswerValidation, validate_answer
from app.classifier.predict import ClassifierError, ComplexityClassifier
from app.classifier.train import MODEL_DIR
from app.database import PersistenceError
from app.escalation import (
    ELIGIBLE_FAILURES, MAX_ATTEMPTS, SMALL, STRONG, EscalationPolicy,
    ExperimentalEscalationPolicy,
)
from app.request_repository import GatewayRepository
from app.llm import InferenceError, InferenceTimeout, MalformedResponse, ModelUnavailable
from app.llm.mock_client import MockLLMClient
from app.schemas import ComplexityTier, ModelResponse, PromptRequest, RoutingDecision
from app.llm.ollama_gateway import OllamaGateway
from app.schemas.response import OllamaResponse
from app.schemas.gateway import EscalationDetails, GatewayRequest, GatewayResponse, GatewayStatus

@dataclass(frozen=True)
class Route:
    decision: RoutingDecision
    confidence: float
    policy_version: str
    classifier_version: str | None = None


class RoutingPolicy(Protocol):
    def route(self, request: PromptRequest) -> Route: ...


@lru_cache(maxsize=1)
def load_classifier(directory: Path) -> ComplexityClassifier:
    return ComplexityClassifier.load(directory)


@dataclass(frozen=True)
class ExperimentalComplexityPolicy:
    model_dir: Path
    medium_candidate: Literal["small", "strong"]
    small: str = SMALL
    strong: str = STRONG

    def route(self, request: PromptRequest) -> Route:
        prediction = load_classifier(self.model_dir).predict_complexity(request.prompt)
        tier = prediction.tier
        if tier == ComplexityTier.MEDIUM:
            model = self.small if self.medium_candidate == "small" else self.strong
            reason = f"Medium complexity uses the configured {self.medium_candidate} candidate."
        elif tier == ComplexityTier.SIMPLE:
            model, reason = self.small, "Simple complexity selects the smaller candidate."
        else:
            model, reason = self.strong, "Complex complexity selects the stronger candidate."
        decision = RoutingDecision(tier=tier, selected_model=model,
                                   reason=f"Experimental, unvalidated policy. {reason}")
        return Route(decision, prediction.confidence, "experimental-complexity-v1", prediction.classifier_version)


def get_policy(request: Request) -> RoutingPolicy:
    settings = request.app.state.settings
    return ExperimentalComplexityPolicy(settings.gateway_classifier_dir or MODEL_DIR,
                                        settings.gateway_medium_candidate,
                                        *candidate_tags(request)[:2])


def candidate_tags(request: Request) -> tuple[str, str, str | None]:
    registry = request.app.state.model_registry
    if registry is None:
        return SMALL, STRONG, STRONG
    fallback = registry.entry(registry.fallback_id).tag if registry.fallback_id else None
    return registry.entry(registry.small_id).tag, registry.entry(registry.strong_id).tag, fallback


def get_mock_client(request: Request) -> MockLLMClient | OllamaGateway:
    return request.app.state.ollama_gateway or MockLLMClient()


def get_repository(request: Request) -> GatewayRepository:
    return request.app.state.gateway_repository


def inference_failure(error: InferenceError, simulated: bool) -> tuple[int, str]:
    mode = "Mock" if simulated else "Ollama"
    if isinstance(error, ModelUnavailable):
        return 503, f"{mode} candidate unavailable"
    if isinstance(error, InferenceTimeout):
        return 504, f"{mode} inference timed out"
    return 502, f"{mode} inference failed"


def get_escalation_policy(request: Request) -> EscalationPolicy:
    small, _, fallback = candidate_tags(request)
    return ExperimentalEscalationPolicy(
        request.app.state.settings.gateway_escalation_enabled and fallback is not None,
        eligible_model=small,
    )


router = APIRouter()


@router.get("/gateway/status", response_model=GatewayStatus, tags=["Gateway"])
def gateway_status(request: Request) -> GatewayStatus:
    registry = request.app.state.model_registry
    enabled = get_escalation_policy(request).enabled
    timeout = 200.0
    if registry is not None:
        timeout = max(entry.timeout_seconds for entry in registry.models if entry.enabled)
        timeout = timeout * (2 if enabled else 1) + 30
    return GatewayStatus(
        inference_mode=request.app.state.settings.gateway_inference_mode,
        escalation_enabled=enabled,
        request_timeout_seconds=timeout,
    )


@router.post("/gateway", response_model=GatewayResponse, tags=["Gateway"],
             summary="Route a prompt and generate a response",
             description="Experimental complexity routing with mock inference by default. "
                         "Model suitability and routing quality are unvalidated.",
             responses={500: {"description": "Answer validator failed"},
                        502: {"description": "Inference failed"},
                        503: {"description": "Classifier, candidate or persistence unavailable"},
                        504: {"description": "Mock inference timeout"}})
async def gateway(request: GatewayRequest, policy: Annotated[RoutingPolicy, Depends(get_policy)],
                  client: Annotated[MockLLMClient | OllamaGateway, Depends(get_mock_client)],
                  repository: Annotated[GatewayRepository, Depends(get_repository)],
                  escalation_policy: Annotated[EscalationPolicy, Depends(get_escalation_policy)],
                  http_request: Request) -> GatewayResponse:
    started = perf_counter()
    request_id = uuid4()
    key = str(request_id)
    simulated = http_request.app.state.settings.gateway_inference_mode == "mock"
    small, _, fallback = candidate_tags(http_request)

    def elapsed_ms() -> float:
        return (perf_counter() - started) * 1000

    async def execute(model: str, number: int) -> tuple[ModelResponse, AnswerValidation, float]:
        inference_started = perf_counter()
        try:
            if simulated:
                result = await client.generate(request.prompt, model)
            else:
                task = asyncio.create_task(client.generate(request.prompt, model))
                try:
                    while not task.done():
                        if await http_request.is_disconnected():
                            raise HTTPException(499, "Client disconnected", headers={"X-Request-ID": key})
                        await asyncio.wait({task}, timeout=0.2)
                    result = task.result()
                finally:
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
            if (result.model != model or result.simulated is not simulated
                    or (not simulated and not isinstance(result, OllamaResponse))):
                raise MalformedResponse("Inference result does not match the requested attempt")
        except InferenceError as exc:
            attempt_latency = (perf_counter() - inference_started) * 1000
            status, message = inference_failure(exc, simulated)
            await run_in_threadpool(repository.finish, key, elapsed_ms(), attempt_number=number,
                                    attempt_latency_ms=attempt_latency, error=(type(exc).__name__, message))
            raise HTTPException(status, message, headers={"X-Request-ID": key}) from exc

        attempt_latency = (perf_counter() - inference_started) * 1000
        try:
            validation = validate_answer(result.response, request.answer_contract)
        except Exception as exc:
            message = "Answer validator unavailable"
            await run_in_threadpool(repository.finish, key, elapsed_ms(), attempt_number=number,
                                    attempt_latency_ms=attempt_latency, response=result,
                                    error=("ValidatorError", message))
            raise HTTPException(500, message, headers={"X-Request-ID": key}) from exc
        return result, validation, attempt_latency

    try:
        await run_in_threadpool(repository.create, key, request.prompt, simulated=simulated)
        try:
            route = await run_in_threadpool(policy.route, PromptRequest(prompt=request.prompt))
        except ClassifierError as exc:
            message = "Complexity classifier unavailable"
            await run_in_threadpool(repository.finish, key, elapsed_ms(),
                                    error=("ClassifierError", message))
            raise HTTPException(503, message, headers={"X-Request-ID": key}) from exc

        await run_in_threadpool(repository.start_attempt, key, route.decision, route.confidence,
                                route.classifier_version, route.policy_version)
        initial_model = route.decision.selected_model
        first, initial_validation, attempt_latency = await execute(initial_model, 1)
        reason = escalation_policy.decide(initial_model, initial_validation)
        number = 1
        latest = selected = first
        latest_validation = final_validation = initial_validation
        if reason == "deterministic_validation_failed":
            eligible = (
                escalation_policy.enabled and initial_model == small and fallback is not None and fallback != initial_model
                and request.answer_contract is not None and initial_validation.status == "FAIL"
                and initial_validation.rule == request.answer_contract.kind
                and (initial_validation.rule, initial_validation.reason) in ELIGIBLE_FAILURES
            )
            if not eligible:
                reason = "ineligible_failure"
            else:
                if await http_request.is_disconnected():
                    raise HTTPException(499, "Client disconnected", headers={"X-Request-ID": key})
                await run_in_threadpool(repository.reserve_escalation, key, first, initial_validation,
                                        attempt_latency, fallback, reason, escalation_policy.version)
                if await http_request.is_disconnected():
                    raise HTTPException(499, "Client disconnected", headers={"X-Request-ID": key})
                number = MAX_ATTEMPTS
                latest, latest_validation, attempt_latency = await execute(fallback, number)
                if latest_validation.status == "PASS":
                    selected, final_validation = latest, latest_validation

        metrics = {}
        if isinstance(selected, OllamaResponse):
            metrics = selected.model_dump(exclude={"model", "response", "latency_ms", "simulated"})
            metrics["inference_wall_ms"] = selected.latency_ms
            if metrics["finish_reason"] not in {"stop", "length"}:
                metrics["finish_reason"] = None

        response = GatewayResponse(
            request_id=request_id, predicted_complexity=route.decision.tier,
            classifier_confidence=route.confidence, selected_model=selected.model,
            routing_reason=route.decision.reason, routing_policy_version=route.policy_version,
            generated_response=selected.response, simulated=selected.simulated,
            processing_latency_ms=elapsed_ms(), answer_validation=final_validation,
            **metrics,
            escalation=EscalationDetails(
                enabled=escalation_policy.enabled, performed=number == MAX_ATTEMPTS, reason=reason,
                policy_version=escalation_policy.version, initial_model=initial_model, final_model=selected.model,
                attempt_count=number, max_attempts=MAX_ATTEMPTS if escalation_policy.enabled else 1,
                initial_validation_status=initial_validation.status, final_validation_status=final_validation.status,
            ),
        )
        await run_in_threadpool(repository.finish, key, response.processing_latency_ms,
                                attempt_number=number, attempt_latency_ms=attempt_latency, response=latest,
                                validation=latest_validation, final_response=selected, escalation_reason=reason,
                                escalation_policy_version=escalation_policy.version)
    except PersistenceError as exc:
        raise HTTPException(503, "Gateway persistence unavailable", headers={"X-Request-ID": key}) from exc
    return response
