"""Store one mutable feedback record for a uniquely identified returned attempt."""
from dataclasses import dataclass
from sqlite3 import Connection
from uuid import UUID

from app.database import Database, PersistenceError
from app.request_repository import utc_now
from app.schemas.feedback import FeedbackInput, FeedbackRecord


class FeedbackNotFound(LookupError):
    """The request or its feedback does not exist."""


class FeedbackIneligible(ValueError):
    """The trace does not identify one successfully returned answer."""


def read_feedback(db: Connection, key: str) -> FeedbackRecord | None:
    row = db.execute(
        """SELECT f.request_id, f.attempt_number, a.attempt_id, a.model_name AS model,
                  a.simulated, f.rating, f.comment IS NOT NULL AS has_comment,
                  f.created_at, f.updated_at
           FROM request_feedback f
           JOIN inference_attempts a ON a.request_id=f.request_id AND a.attempt_number=f.attempt_number
           WHERE f.request_id=?""",
        (key,),
    ).fetchone()
    return FeedbackRecord.model_validate(dict(row)) if row is not None else None


@dataclass(frozen=True)
class FeedbackRepository:
    database: Database

    def get(self, request_id: UUID) -> FeedbackRecord | None:
        with self.database.connection() as db:
            return read_feedback(db, str(request_id))

    def save(self, request_id: UUID, feedback: FeedbackInput) -> tuple[FeedbackRecord, bool]:
        key = str(request_id)
        with self.database.transaction() as db:
            request = db.execute(
                "SELECT status, completed_at, final_model FROM gateway_requests WHERE request_id=?",
                (key,),
            ).fetchone()
            if request is None:
                raise FeedbackNotFound
            if request["status"] != "succeeded" or not request["completed_at"] or not request["final_model"]:
                raise FeedbackIneligible
            attempts = db.execute(
                """SELECT attempt_number FROM inference_attempts
                   WHERE request_id=? AND model_name=? AND status='succeeded' AND completed_at IS NOT NULL
                   LIMIT 2""",
                (key, request["final_model"]),
            ).fetchall()
            if len(attempts) != 1:
                raise FeedbackIneligible
            number = attempts[0]["attempt_number"]
            previous = db.execute(
                "SELECT attempt_number FROM request_feedback WHERE request_id=?", (key,),
            ).fetchone()
            if previous is not None and previous["attempt_number"] != number:
                raise FeedbackIneligible
            timestamp = utc_now()
            db.execute(
                """INSERT INTO request_feedback(request_id,attempt_number,rating,comment,created_at,updated_at)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(request_id) DO UPDATE SET rating=excluded.rating,
                   comment=excluded.comment, updated_at=excluded.updated_at""",
                (key, number, feedback.rating, feedback.comment, timestamp, timestamp),
            )
            saved = read_feedback(db, key)
            if saved is None:
                raise PersistenceError("Feedback record was not persisted")
            return saved, previous is None
