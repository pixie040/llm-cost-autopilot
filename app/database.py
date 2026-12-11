"""SQLite connection and versioned gateway schema."""
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

SCHEMA_VERSION = 1
SCHEMA = (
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
            with closing(sqlite3.connect(self.path, timeout=5, isolation_level=None)) as connection:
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
        with self.connection() as connection:
            if connection.execute("PRAGMA journal_mode = WAL").fetchone()[0] != "wal":
                raise PersistenceError("SQLite WAL could not be enabled")
        with self.transaction() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            if version != 0:
                raise PersistenceError("Unsupported SQLite schema version")
            for statement in SCHEMA:
                connection.execute(statement)
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
