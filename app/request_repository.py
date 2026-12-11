"""Atomic gateway request and attempt operations."""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from sqlite3 import Cursor
from typing import Literal

from app.answer_validation import AnswerValidation
from app.database import Database, PersistenceError
from app.schemas import ModelResponse, RoutingDecision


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
               error: tuple[str, str] | None = None) -> None:
        if (response is None) == (error is None) or (response is not None and attempt_number is None):
            raise ValueError("Provide a response with an attempt, or a failure")
        if validation is not None and response is None:
            raise ValueError("Answer validation requires a generated response")
        status: Literal["succeeded", "failed"] = "succeeded" if response is not None else "failed"
        error_type, error_message = error or (None, None)
        completed = utc_now()
        with self.database.transaction() as connection:
            if attempt_number is not None:
                require_pending(connection.execute(
                    """UPDATE inference_attempts SET completed_at=?, status=?, latency_ms=?,
                    prompt_tokens=?, completion_tokens=?, error_type=?, error_message=?,
                    validation_status=?, validation_rule=?, validation_reason=?, validator_version=?
                    WHERE request_id=? AND attempt_number=? AND status='pending'""",
                    (completed, status, attempt_latency_ms, response.input_tokens if response else None,
                     response.output_tokens if response else None, error_type, error_message,
                     validation.status if validation else None, validation.rule if validation else None,
                     validation.reason if validation else None, validation.validator_version if validation else None,
                     request_id, attempt_number),
                ))
            require_pending(connection.execute(
                """UPDATE gateway_requests SET completed_at=?, status=?, total_latency_ms=?,
                final_response=?, error_type=?, error_message=? WHERE request_id=? AND status='pending'""",
                (completed, status, total_latency_ms,
                 response.response if response and self.store_responses else None,
                 error_type, error_message, request_id),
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
