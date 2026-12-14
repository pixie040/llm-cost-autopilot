"""Bounded read-only queries over the existing gateway database."""
from dataclasses import dataclass
from uuid import UUID

from app.database import Database
from app.schemas.history import HistoryPageQuery, HistoryQuery

SUMMARY_FIELDS = """
    r.request_id, r.created_at, r.completed_at, r.status,
    r.predicted_complexity, r.complexity_confidence, r.selected_model AS initial_model,
    r.final_model, final.validation_status AS final_validation_status,
    CASE
        WHEN second.attempt_id IS NOT NULL THEN
            CASE WHEN second.completed_at IS NOT NULL THEN 1 END
        WHEN r.escalation_policy_version IS NOT NULL THEN 0
    END AS escalation_performed,
    (SELECT count(*) FROM inference_attempts a WHERE a.request_id=r.request_id) AS attempt_count,
    r.simulated, r.total_latency_ms
"""
REQUEST_SOURCE = """
    FROM gateway_requests r
    LEFT JOIN inference_attempts second ON second.request_id=r.request_id AND second.attempt_number=2
    LEFT JOIN inference_attempts final ON final.attempt_id=(
        SELECT min(a.attempt_id) FROM inference_attempts a
        WHERE a.request_id=r.request_id AND a.model_name=r.final_model AND a.status='succeeded'
        HAVING count(*)=1
    )
"""
ATTEMPTS_SQL = """
    SELECT attempt_id, attempt_number, model_name, started_at, completed_at,
           status, simulated, latency_ms, load_duration_ms, model_digest, total_duration_ms,
           prompt_eval_duration_ms, generation_duration_ms, prompt_tokens, completion_tokens,
           finish_reason, truncated, validation_status, validation_rule, validation_reason,
           validator_version, error_type
    FROM inference_attempts WHERE request_id=? ORDER BY attempt_number LIMIT ? OFFSET ?
"""


@dataclass(frozen=True)
class HistoryRepository:
    database: Database

    def list_requests(self, query: HistoryQuery) -> list[dict]:
        conditions = []
        parameters = []
        for column, value in (
            ("status", query.status), ("final_model", query.model),
            ("predicted_complexity", query.predicted_complexity), ("simulated", query.simulated),
            ("final_validation_status", query.validation_status),
            ("escalation_performed", query.escalation_performed),
        ):
            if value is not None:
                conditions.append(f"{column}=?")
                parameters.append(value)
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        with self.database.connection() as db:
            rows = db.execute(
                f"""SELECT * FROM (SELECT {SUMMARY_FIELDS} {REQUEST_SOURCE}) history
                {where} ORDER BY created_at DESC, request_id DESC LIMIT ? OFFSET ?""",
                (*parameters, query.limit + 1, query.offset),
            )
            return [dict(row) for row in rows]

    def get_detail(self, request_id: UUID) -> dict | None:
        with self.database.connection() as db:
            row = db.execute(
                f"""SELECT {SUMMARY_FIELDS}, r.classifier_version, r.routing_reason,
                r.routing_policy_version, r.escalation_reason, r.escalation_policy_version, r.error_type,
                final.attempt_id AS final_attempt_id, final.latency_ms AS final_attempt_latency_ms,
                final.prompt_tokens AS final_prompt_tokens, final.completion_tokens AS final_completion_tokens
                {REQUEST_SOURCE} WHERE r.request_id=?""",
                (str(request_id),),
            ).fetchone()
            return dict(row) if row is not None else None

    def list_attempts(self, request_id: UUID, page: HistoryPageQuery) -> list[dict] | None:
        key = str(request_id)
        with self.database.connection() as db:
            # Use one read snapshot so a missing request and an empty page remain distinct.
            db.execute("BEGIN")
            exists = db.execute("SELECT 1 FROM gateway_requests WHERE request_id=?", (key,)).fetchone()
            if not exists:
                return None
            return [dict(row) for row in db.execute(ATTEMPTS_SQL, (key, page.limit + 1, page.offset))]
