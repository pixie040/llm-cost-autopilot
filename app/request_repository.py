"""Atomic gateway request and attempt operations."""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from sqlite3 import Connection, Cursor
from typing import Literal

from app.answer_validation import AnswerValidation
from app.database import Database, PersistenceError
from app.schemas import ModelResponse, RoutingDecision
from app.schemas.response import OllamaResponse


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def require_pending(cursor: Cursor) -> None:
    if cursor.rowcount != 1:
        raise PersistenceError("Expected one pending record")


@dataclass(frozen=True)
class GatewayRepository:
    database: Database
    store_prompts: bool = False
    store_responses: bool = False

    def create(self, request_id: str, prompt: str, *, simulated: bool) -> None:
        with self.database.transaction() as connection:
            connection.execute(
                """INSERT INTO gateway_requests
                (request_id, created_at, prompt, prompt_fingerprint, status, simulated)
                VALUES (?, ?, ?, ?, 'pending', ?)""",
                (request_id, utc_now(), prompt if self.store_prompts else None,
                 sha256(prompt.encode()).hexdigest() if self.store_prompts else None, simulated),
            )

    def start_attempt(self, request_id: str, decision: RoutingDecision, confidence: float,
                      classifier_version: str | None, policy_version: str, *,
                      attempt_number: int = 1) -> None:
        with self.database.transaction() as connection:
            require_pending(connection.execute(
                """UPDATE gateway_requests SET predicted_complexity=?, complexity_confidence=?,
                classifier_version=?, selected_model=?, routing_reason=?, routing_policy_version=?
                WHERE request_id=? AND status='pending'""",
                (decision.tier, confidence, classifier_version, decision.selected_model,
                 decision.reason, policy_version, request_id),
            ))
            connection.execute(
                """INSERT INTO inference_attempts
                (request_id, attempt_number, model_name, started_at, status, simulated)
                SELECT request_id, ?, ?, ?, 'pending', simulated FROM gateway_requests WHERE request_id=?""",
                (attempt_number, decision.selected_model, utc_now(), request_id),
            )

    def finish(self, request_id: str, total_latency_ms: float, *, attempt_number: int | None = None,
               attempt_latency_ms: float | None = None, response: ModelResponse | None = None,
               validation: AnswerValidation | None = None,
               error: tuple[str, str] | None = None, final_response: ModelResponse | None = None,
               escalation_reason: str | None = None, escalation_policy_version: str | None = None) -> None:
        if (response is None and error is None) or (response is not None and attempt_number is None):
            raise ValueError("Provide a response with an attempt, or a failure")
        if validation is not None and response is None:
            raise ValueError("Answer validation requires a generated response")
        status: Literal["succeeded", "failed"] = "failed" if error else "succeeded"
        selected = (final_response or response) if not error else None
        error_type, error_message = error or (None, None)
        completed = utc_now()
        with self.database.transaction() as connection:
            if attempt_number is not None:
                self._finish_attempt(connection, request_id, attempt_number, completed,
                                     attempt_latency_ms, response, validation, error)
            require_pending(connection.execute(
                """UPDATE gateway_requests SET completed_at=?, status=?, total_latency_ms=?,
                final_response=?, error_type=?, error_message=?, final_model=?,
                escalation_reason=COALESCE(?, escalation_reason),
                escalation_policy_version=COALESCE(?, escalation_policy_version)
                WHERE request_id=? AND status='pending'""",
                (completed, status, total_latency_ms,
                 selected.response if selected and self.store_responses else None,
                 error_type, error_message, selected.model if selected else None,
                 escalation_reason, escalation_policy_version, request_id),
            ))

    def reserve_escalation(self, request_id: str, response: ModelResponse, validation: AnswerValidation,
                           latency_ms: float, model: str, reason: str, policy_version: str) -> None:
        completed = utc_now()
        with self.database.transaction() as connection:
            self._finish_attempt(connection, request_id, 1, completed, latency_ms, response, validation, None)
            require_pending(connection.execute(
                """UPDATE gateway_requests SET escalation_reason=?, escalation_policy_version=?
                WHERE request_id=? AND status='pending'""",
                (reason, policy_version, request_id),
            ))
            connection.execute(
                """INSERT INTO inference_attempts
                (request_id, attempt_number, model_name, started_at, status, simulated)
                SELECT request_id, 2, ?, ?, 'pending', simulated FROM gateway_requests WHERE request_id=?""",
                (model, utc_now(), request_id),
            )

    @staticmethod
    def _finish_attempt(connection: Connection, request_id: str, number: int, completed: str,
                        latency_ms: float | None, response: ModelResponse | None,
                        validation: AnswerValidation | None, error: tuple[str, str] | None) -> None:
        error_type, error_message = error or (None, None)
        metrics = response if isinstance(response, OllamaResponse) else None
        require_pending(connection.execute(
            """UPDATE inference_attempts SET completed_at=?, status=?, latency_ms=?,
            prompt_tokens=?, completion_tokens=?, error_type=?, error_message=?,
            validation_status=?, validation_rule=?, validation_reason=?, validator_version=?,
            model_digest=?, total_duration_ms=?, load_duration_ms=?, prompt_eval_duration_ms=?,
            generation_duration_ms=?, finish_reason=?, truncated=?
            WHERE request_id=? AND attempt_number=? AND status='pending'""",
            (completed, "succeeded" if response is not None else "failed", metrics.latency_ms if metrics else latency_ms,
             response.input_tokens if response else None, response.output_tokens if response else None,
             error_type, error_message, validation.status if validation else None,
             validation.rule if validation else None, validation.reason if validation else None,
             validation.validator_version if validation else None,
             metrics.model_digest if metrics else None, metrics.total_duration_ms if metrics else None,
             metrics.load_duration_ms if metrics else None, metrics.prompt_eval_duration_ms if metrics else None,
             metrics.generation_duration_ms if metrics else None, metrics.finish_reason if metrics else None,
             metrics.truncated if metrics else None, request_id, number),
        ))

    def get_request(self, request_id: str) -> dict | None:
        with self.database.connection() as connection:
            row = connection.execute(
                "SELECT * FROM gateway_requests WHERE request_id=?", (request_id,)
            ).fetchone()
            return dict(row) if row is not None else None

    def get_attempts(self, request_id: str) -> list[dict]:
        with self.database.connection() as connection:
            rows = connection.execute(
                "SELECT * FROM inference_attempts WHERE request_id=? ORDER BY attempt_number", (request_id,)
            )
            return [dict(row) for row in rows]
