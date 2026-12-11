"""Read-only aggregate queries. All result sets are groups or bounded buckets."""
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from sqlite3 import Connection

from app.database import Database
from app.schemas.analytics import AnalyticsQuery

FACTS = """
, facts AS (
    SELECT c.*, first.validation_status AS first_validation, second.validation_status AS second_validation,
           second.model_name AS second_model, second.completed_at IS NOT NULL AS escalated, final.validation_status AS final_validation,
           final.attempt_id IS NOT NULL AS eligible_feedback, f.rating,
           (SELECT count(*) FROM inference_attempts a WHERE a.request_id=c.request_id) AS attempts,
           EXISTS(SELECT 1 FROM inference_attempts a
                  WHERE a.request_id=c.request_id AND a.completed_at IS NOT NULL) AS executed,
           second.completed_at IS NOT NULL AND first.validation_status='FAIL'
               AND c.escalation_reason='deterministic_validation_failed' AS recovery_eligible
    FROM cohort c
    LEFT JOIN inference_attempts first ON first.request_id=c.request_id AND first.attempt_number=1
    LEFT JOIN inference_attempts second ON second.request_id=c.request_id AND second.attempt_number=2
    LEFT JOIN inference_attempts final ON final.attempt_id=(
        SELECT min(a.attempt_id) FROM inference_attempts a
        WHERE a.request_id=c.request_id AND a.model_name=c.final_model AND a.status='succeeded'
              AND a.completed_at IS NOT NULL AND c.status='succeeded' AND c.completed_at IS NOT NULL
        HAVING count(*)=1
    )
    LEFT JOIN request_feedback f ON f.request_id=c.request_id AND f.attempt_number=final.attempt_number
)
"""
ATTEMPT_SOURCE = "FROM inference_attempts a JOIN cohort c ON c.request_id=a.request_id"


def validation_counts(column: str, population: str = "1") -> str:
    return f"""
        count(CASE WHEN ({population}) AND {column}='PASS' THEN 1 END) AS passed,
        count(CASE WHEN ({population}) AND {column}='FAIL' THEN 1 END) AS failed,
        count(CASE WHEN ({population}) AND {column}='UNVERIFIED' THEN 1 END) AS unverified,
        count(CASE WHEN ({population}) AND {column} IS NULL THEN 1 END) AS missing
    """


def feedback_counts() -> str:
    return """count(rating) AS count,
              count(CASE WHEN rating='helpful' THEN 1 END) AS helpful,
              count(CASE WHEN rating='unhelpful' THEN 1 END) AS unhelpful"""


@dataclass(frozen=True)
class Snapshot:
    db: Connection
    cohort: str
    parameters: tuple

    def rows(self, select: str, *, ctes: str = "", parameters: tuple = ()) -> list[dict]:
        return [dict(row) for row in self.db.execute(
            self.cohort + ctes + select, (*self.parameters, *parameters)
        )]

    def latency(self, source: str, *, by_model: bool = False) -> list[dict]:
        keys = "simulated, model" if by_model else "simulated"
        return self.rows(
            f"""SELECT {keys}, count(*) AS samples, avg(ms) AS mean_ms, min(ms) AS min_ms,
                max(ms) AS max_ms, avg(CASE WHEN rn IN ((n+1)/2,(n+2)/2) THEN ms END) AS p50_ms,
                max(CASE WHEN rn=(95*n+99)/100 THEN ms END) AS p95_ms
                FROM ranked GROUP BY {keys}""",
            ctes=f""", samples AS ({source}), ranked AS (
                SELECT *, row_number() OVER (PARTITION BY {keys} ORDER BY ms) AS rn,
                count(*) OVER (PARTITION BY {keys}) AS n FROM samples WHERE ms IS NOT NULL
            )""",
        )


@dataclass(frozen=True)
class AnalyticsRepository:
    database: Database

    @contextmanager
    def snapshot(self, query: AnalyticsQuery) -> Iterator[Snapshot]:
        conditions = ["created_at>=?", "created_at<?"]
        assert query.start is not None and query.end is not None
        parameters = [query.start.isoformat(), query.end.isoformat()]
        for column, value in (
            ("simulated", query.simulated), ("selected_model", query.initial_model),
            ("final_model", query.final_model), ("predicted_complexity", query.predicted_complexity),
            ("status", query.status),
        ):
            if value is not None:
                conditions.append(f"{column}=?")
                parameters.append(value)
        cohort = """WITH cohort AS (
            SELECT request_id,created_at,completed_at,status,simulated,predicted_complexity,
                   selected_model,final_model,total_latency_ms,escalation_reason
            FROM gateway_requests WHERE """ + " AND ".join(conditions) + ")"
        with self.database.connection() as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield Snapshot(db, cohort, tuple(parameters))
