from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import sqlite3
from uuid import uuid4

import pytest

from app.database import Database, PersistenceError
from app.request_repository import GatewayRepository
from app.schemas import ModelResponse, RoutingDecision


@pytest.fixture
def database(tmp_path):
    database = Database(tmp_path / "nested" / "gateway.sqlite3")
    database.initialize()
    return database


def test_schema_and_closure(database):
    with database.connection() as connection:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
        assert {"gateway_requests", "inference_attempts", "gateway_requests_created_at"} <= names
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


def test_invalid_path_and_schema(tmp_path, database):
    with pytest.raises(PersistenceError):
        Database(tmp_path).initialize()
    with database.transaction() as connection:
        connection.execute("PRAGMA user_version = 99")
    with pytest.raises(PersistenceError, match="Unsupported"):
        database.initialize()


def test_orphan_attempt_rejected(database):
    with pytest.raises(PersistenceError):
        with database.transaction() as connection:
            connection.execute("""INSERT INTO inference_attempts
                (request_id, attempt_number, model_name, started_at, status, simulated)
                VALUES ('missing',1,'fixture','fixture','pending',1)""")


def test_round_trip_privacy_and_reopen(database):
    repository = GatewayRepository(database, store_prompts=True, store_responses=True)
    prompt = "Unicode Ã©\n' ); DROP TABLE gateway_requests; --"
    key = str(uuid4())
    repository.create(key, prompt, simulated=True)
    decision = RoutingDecision(tier="simple", selected_model="fixture", reason="test")
    repository.start_attempt(key, decision, .8, "fixture-v1", "routing-v1")
    response = ModelResponse(model="fixture",response=prompt,latency_ms=1,simulated=True)
    repository.finish(key, 2, attempt_number=1, attempt_latency_ms=1, response=response)
    reopened = Database(database.path)
    reopened.initialize()
    persisted = GatewayRepository(reopened).get_request(key)
    assert persisted["prompt"] == persisted["final_response"] == prompt
    assert len(persisted["prompt_fingerprint"]) == 64
    for field in ("created_at", "completed_at"):
        assert datetime.fromisoformat(persisted[field]).utcoffset() == timedelta(0)


def test_duplicate_and_rollback(database):
    repository = GatewayRepository(database)
    repository.create("id", "private", simulated=True)
    with pytest.raises(PersistenceError):
        repository.create("id", "duplicate", simulated=True)
    first = RoutingDecision(tier="simple",selected_model="first",reason="first")
    second = RoutingDecision(tier="complex",selected_model="second",reason="second")
    repository.start_attempt("id",first,.8,None,"v1")
    with pytest.raises(PersistenceError):
        repository.start_attempt("id",second,.9,None,"v2")
    assert repository.get_request("id")["selected_model"] == "first"
    assert repository.get_request("id")["prompt_fingerprint"] is None
    assert len(repository.get_attempts("id")) == 1
    database.initialize()
    assert repository.get_request("id")["status"] == "pending"


def test_parallel_writes(database):
    repository = GatewayRepository(database)
    def insert(_: int) -> str:
        key = str(uuid4())
        repository.create(key,"sample",simulated=True)
        return key
    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(insert,range(20)))
    assert len(set(ids)) == 20
    assert all(repository.get_request(key)["status"] == "pending" for key in ids)

def test_simultaneous_initialization_of_new_database(tmp_path):
    from threading import Barrier

    path = tmp_path / "first-start.sqlite3"
    gate = Barrier(8)

    def initialize(_: int) -> None:
        gate.wait(timeout=10)
        Database(path).initialize()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(initialize, range(8)))
    with Database(path).connection() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 5
        assert connection.execute("SELECT count(*) FROM gateway_requests").fetchone()[0] == 0
