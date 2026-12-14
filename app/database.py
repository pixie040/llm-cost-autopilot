"""SQLite connection and versioned gateway schema."""
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic, sleep

SCHEMA_VERSION = 5
BUSY_TIMEOUT_SECONDS = 5
M09_SCHEMA = (
    """CREATE TABLE gateway_requests (
        request_id TEXT PRIMARY KEY NOT NULL,
        created_at TEXT NOT NULL, completed_at TEXT,
        prompt TEXT, prompt_fingerprint TEXT,
        predicted_complexity TEXT, complexity_confidence REAL, classifier_version TEXT,
        selected_model TEXT, routing_reason TEXT, routing_policy_version TEXT,
        status TEXT NOT NULL CHECK(status IN ('pending','succeeded','failed','interrupted')),
        simulated INTEGER NOT NULL CHECK(simulated IN (0,1)),
        total_latency_ms REAL, final_response TEXT, error_type TEXT, error_message TEXT
    )""",
    """CREATE TABLE inference_attempts (
        attempt_id INTEGER PRIMARY KEY,
        request_id TEXT NOT NULL REFERENCES gateway_requests(request_id),
        attempt_number INTEGER NOT NULL CHECK(attempt_number > 0),
        model_name TEXT NOT NULL, started_at TEXT NOT NULL, completed_at TEXT,
        status TEXT NOT NULL CHECK(status IN ('pending','succeeded','failed','interrupted')),
        simulated INTEGER NOT NULL CHECK(simulated IN (0,1)),
        latency_ms REAL, load_duration_ms REAL, prompt_tokens INTEGER, completion_tokens INTEGER,
        finish_reason TEXT, truncated INTEGER CHECK(truncated IN (0,1)),
        error_type TEXT, error_message TEXT, UNIQUE(request_id, attempt_number)
    )""",
    "CREATE INDEX gateway_requests_created_at ON gateway_requests(created_at)",
)


class PersistenceError(RuntimeError):
    """The gateway could not durably record a lifecycle operation."""


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        try:
            with closing(sqlite3.connect(self.path, timeout=BUSY_TIMEOUT_SECONDS, isolation_level=None)) as connection:
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys = ON")
                yield connection
        except (sqlite3.Error, OSError) as exc:
            raise PersistenceError("SQLite operation failed") from exc

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            with connection:
                yield connection

    def initialize(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PersistenceError("Could not create SQLite directory") from exc
        self._enable_wal()
        with self.transaction() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4, SCHEMA_VERSION):
                raise PersistenceError("Unsupported SQLite schema version")
            if version == 0:
                for statement in M09_SCHEMA:
                    connection.execute(statement)
                version = 1
            if version == 1:
                connection.execute(
                    """ALTER TABLE inference_attempts ADD COLUMN validation_status TEXT
                    CHECK(validation_status IN ('PASS','FAIL','UNVERIFIED'))"""
                )
                connection.execute("ALTER TABLE inference_attempts ADD COLUMN validation_rule TEXT")
                connection.execute("ALTER TABLE inference_attempts ADD COLUMN validation_reason TEXT")
                connection.execute("ALTER TABLE inference_attempts ADD COLUMN validator_version TEXT")
                version = 2
            if version == 2:
                connection.execute("ALTER TABLE gateway_requests ADD COLUMN final_model TEXT")
                connection.execute("ALTER TABLE gateway_requests ADD COLUMN escalation_reason TEXT")
                connection.execute("ALTER TABLE gateway_requests ADD COLUMN escalation_policy_version TEXT")
                version = 3
            if version == 3:
                connection.execute(
                    """CREATE TABLE request_feedback (
                        request_id TEXT PRIMARY KEY NOT NULL,
                        attempt_number INTEGER NOT NULL,
                        rating TEXT NOT NULL CHECK(rating IN ('helpful','unhelpful')),
                        comment TEXT CHECK(comment IS NULL OR length(comment) BETWEEN 1 AND 1000),
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        FOREIGN KEY(request_id, attempt_number)
                            REFERENCES inference_attempts(request_id, attempt_number)
                    )"""
                )
                version = 4
            if version == 4:
                connection.execute("ALTER TABLE inference_attempts ADD COLUMN model_digest TEXT")
                connection.execute("ALTER TABLE inference_attempts ADD COLUMN total_duration_ms REAL")
                connection.execute("ALTER TABLE inference_attempts ADD COLUMN prompt_eval_duration_ms REAL")
                connection.execute("ALTER TABLE inference_attempts ADD COLUMN generation_duration_ms REAL")
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


    def _enable_wal(self) -> None:
        # The initial journal-mode transition can report BUSY before SQLite's
        # normal busy handler waits. Retry only this idempotent startup operation.
        deadline = monotonic() + BUSY_TIMEOUT_SECONDS
        while True:
            try:
                with self.connection() as connection:
                    mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                if mode != "wal":
                    raise PersistenceError("SQLite WAL could not be enabled")
                return
            except PersistenceError as exc:
                code = getattr(exc.__cause__, "sqlite_errorcode", 0)
                remaining = deadline - monotonic()
                if code & 0xff not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or remaining <= 0:
                    raise
                sleep(min(0.05, remaining))
