import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from threading import Barrier
from uuid import uuid4

import httpx
import pytest

from app.answer_validation import validate_answer
from app.config import Settings
from app.database import Database, PersistenceError
from app.escalation import SMALL, STRONG
from app.gateway import Route, get_mock_client, get_policy
from app.main import create_app
from app.schemas import ModelResponse, RoutingDecision


def make_app(tmp_path, *, comments=False):
    return create_app(Settings(
        _env_file=None, gateway_database_path=tmp_path / "feedback.sqlite3",
        gateway_store_feedback_comments=comments, gateway_escalation_enabled=True,
    ))


@asynccontextmanager
async def connect(app):
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


def seed_returned(app, *, selected=SMALL):
    repo = app.state.gateway_repository
    key = str(uuid4())
    repo.create(key, "private prompt", simulated=True)
    repo.start_attempt(key, RoutingDecision(tier="simple", selected_model=SMALL, reason="fixture"),
                       .8, "test", "test")
    first = ModelResponse(model=SMALL, response="private answer", simulated=True, latency_ms=0)
    if selected == SMALL:
        repo.finish(key, 1, attempt_number=1, response=first)
    else:
        repo.reserve_escalation(key, first, validate_answer(first.response, None), 1, STRONG,
                                "deterministic_validation_failed", "test")
        second = ModelResponse(model=STRONG, response="private answer two", simulated=True, latency_ms=0)
        repo.finish(key, 2, attempt_number=2, response=second)
    return key


@pytest.mark.parametrize("validation", ["PASS", "FAIL", "UNVERIFIED"])
def test_feedback_tracks_returned_gateway_attempt(tmp_path, validation, monkeypatch):
    app = make_app(tmp_path)
    calls = []

    class Policy:
        def route(self, request):
            calls.append("route")
            return Route(RoutingDecision(tier="simple", selected_model=SMALL, reason="fixture"), .8, "test")

    class Mock:
        async def generate(self, prompt, model):
            calls.append(model)
            text = "correct" if model == STRONG and validation == "PASS" else "private answer"
            return ModelResponse(model=model, response=text, simulated=True, latency_ms=0)

    def forbidden(*args):
        raise AssertionError("Feedback must never load the classifier or call inference")

    app.dependency_overrides[get_policy] = Policy
    app.dependency_overrides[get_mock_client] = Mock
    monkeypatch.setattr("app.gateway.load_classifier", forbidden)

    async def exercise():
        async with connect(app) as client:
            answer = await client.post("/gateway", json={
                "prompt":"private prompt",
                "answer_contract": None if validation == "UNVERIFIED" else {"kind":"exact_text","expected":"correct"},
            })
            assert answer.status_code == 200
            body = answer.json()
            key = body["request_id"]
            assert calls == (["route",SMALL] if validation == "UNVERIFIED" else ["route",SMALL,STRONG])
            app.dependency_overrides[get_policy] = forbidden
            app.dependency_overrides[get_mock_client] = forbidden
            path = f"/requests/{key}/feedback"
            assert (await client.get(path)).status_code == 404
            created = await client.put(path,json={"rating":"helpful"})
            assert created.status_code == 201
            record = created.json()
            assert record["model"] == body["selected_model"] == (STRONG if validation == "PASS" else SMALL)
            assert record["attempt_number"] == (2 if validation == "PASS" else 1) and record["simulated"]
            assert record["source"] == "user_feedback" and not record["has_comment"]
            assert "private" not in created.text and "correct" not in created.text
            updated = await client.put(path,json={"rating":"unhelpful"})
            assert updated.status_code == 200
            assert updated.json()["created_at"] == record["created_at"]
            assert updated.json()["attempt_id"] == record["attempt_id"]
            assert updated.json() == (await client.get(path)).json()
            detail = (await client.get(f"/requests/{key}")).json()
            assert detail["final_validation_status"] == validation
            assert detail["final_attempt_id"] == record["attempt_id"]
            assert "rating" not in detail
            assert calls == (["route",SMALL] if validation == "UNVERIFIED" else ["route",SMALL,STRONG])

    asyncio.run(exercise())


def test_feedback_rejects_unknown_unreturned_and_invalid_inputs(tmp_path):
    app = make_app(tmp_path)
    repo = app.state.gateway_repository

    async def exercise():
        async with connect(app) as client:
            key = seed_returned(app)
            pending, failed, legacy, ambiguous = (str(uuid4()) for _ in range(4))
            for each in (pending,failed,legacy,ambiguous):
                repo.create(each,"text",simulated=True)
            repo.finish(failed,1,error=("ClassifierError","controlled"))
            with repo.database.transaction() as db:
                db.execute("UPDATE gateway_requests SET status='succeeded',completed_at=created_at WHERE request_id=?",
                           (legacy,))
                db.execute("UPDATE gateway_requests SET status='succeeded',completed_at=created_at,final_model=? WHERE request_id=?",
                           (SMALL,ambiguous))
                for number in (1,2):
                    db.execute("""INSERT INTO inference_attempts
                        (request_id,attempt_number,model_name,started_at,completed_at,status,simulated)
                        SELECT request_id,?,?,created_at,created_at,'succeeded',1 FROM gateway_requests WHERE request_id=?""",
                        (number,SMALL,ambiguous))
            for candidate in (pending,failed,legacy,ambiguous):
                reply = await client.put(f"/requests/{candidate}/feedback",json={"rating":"helpful"})
                assert reply.status_code == 409
            assert (await client.put(f"/requests/{uuid4()}/feedback",json={"rating":"helpful"})).status_code == 404
            assert (await client.put("/requests/nope/feedback",json={"rating":"helpful"})).status_code == 422
            for body in ({"rating":"correct"}, {"rating":"helpful","model":STRONG},
                         {"rating":"helpful","comment":"private"}, {"rating":"helpful","comment":"\0"}):
                assert (await client.put(f"/requests/{key}/feedback",json=body)).status_code == 422
            with repo.database.connection() as db:
                assert db.execute("SELECT count(*) FROM request_feedback").fetchone()[0] == 0

    asyncio.run(exercise())


def test_enabled_comments_are_stored_but_never_serialized(tmp_path):
    app = make_app(tmp_path, comments=True)
    async def exercise():
        async with connect(app) as client:
            key = seed_returned(app)
            path = f"/requests/{key}/feedback"
            comment = "quote ' and newline\ntext"
            result = await client.put(path,json={"rating":"helpful","comment":comment})
            assert result.status_code == 201 and result.json()["has_comment"]
            for read_path in (path, "/requests", f"/requests/{key}", f"/requests/{key}/attempts"):
                response = await client.get(read_path)
                assert response.status_code == 200 and "quote" not in response.text
            with app.state.gateway_repository.database.connection() as db:
                assert db.execute("SELECT comment FROM request_feedback").fetchone()[0] == comment
            result = await client.put(path,json={"rating":"unhelpful"})
            assert result.status_code == 200 and not result.json()["has_comment"]
    asyncio.run(exercise())


def test_concurrent_upserts_and_failed_write_are_atomic(tmp_path):
    app = make_app(tmp_path)
    async def exercise():
        async with connect(app) as client:
            key = seed_returned(app, selected=STRONG)
            path = f"/requests/{key}/feedback"
            results = await asyncio.gather(*(client.put(path,json={"rating":rating})
                                            for rating in ["helpful","unhelpful"]*6))
            assert sorted(r.status_code for r in results) == [200]*11+[201]
            assert len({r.json()["created_at"] for r in results}) == 1
            assert all(r.json()["attempt_number"] == 2 for r in results)
            before = (await client.get(path)).json()
            with app.state.gateway_repository.database.transaction() as db:
                assert db.execute("SELECT count(*) FROM request_feedback").fetchone()[0] == 1
                db.execute("""CREATE TRIGGER fail_feedback BEFORE UPDATE ON request_feedback
                              BEGIN SELECT RAISE(ABORT,'private DB details'); END""")
            failed = await client.put(path,json={"rating":"helpful"})
            assert failed.status_code == 503 and "private" not in failed.text
            assert (await client.get(path)).json() == before
    asyncio.run(exercise())


def test_v3_migration_and_conflict_preserve_existing_trace(tmp_path):
    app = make_app(tmp_path)
    db = app.state.gateway_repository.database
    db.initialize()
    key = seed_returned(app, selected=STRONG)
    with db.transaction() as conn:
        conn.execute("DROP TABLE request_feedback")
        for column in ("model_digest", "total_duration_ms", "prompt_eval_duration_ms", "generation_duration_ms"):
            conn.execute(f"ALTER TABLE inference_attempts DROP COLUMN {column}")
        conn.execute("PRAGMA user_version=3")
        conn.execute("CREATE TABLE request_feedback (existing TEXT)")
        before_request = tuple(conn.execute("SELECT * FROM gateway_requests").fetchone())
        before_attempts = [tuple(row) for row in conn.execute("SELECT * FROM inference_attempts ORDER BY attempt_number")]
    with pytest.raises(PersistenceError):
        db.initialize()
    with db.transaction() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 3
        assert conn.execute("PRAGMA table_info(request_feedback)").fetchone()["name"] == "existing"
        conn.execute("DROP TABLE request_feedback")
    gate = Barrier(8)

    def initialize(_: int) -> None:
        gate.wait(timeout=10)
        Database(db.path).initialize()

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(initialize, range(8)))
    with db.connection() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 5
        assert tuple(conn.execute("SELECT * FROM gateway_requests").fetchone()) == before_request
        assert [tuple(row) for row in conn.execute("SELECT * FROM inference_attempts ORDER BY attempt_number")] == [(*row, None, None, None, None) for row in before_attempts]
    with pytest.raises(PersistenceError):
        with db.transaction() as conn:
            conn.execute("INSERT INTO request_feedback VALUES(?,3,'helpful',NULL,'x','x')",(key,))


@pytest.mark.parametrize("comments_enabled", [False, True])
def test_invalid_feedback_never_echoes_submitted_comment(tmp_path, comments_enabled):
    app = make_app(tmp_path, comments=comments_enabled)

    async def exercise():
        async with connect(app) as client:
            key = seed_returned(app)
            path = f"/requests/{key}/feedback"
            sensitive = "private feedback payload"
            for body in ({"comment": sensitive}, {"rating":"helpful", "comment":sensitive*100},
                         {"rating":"helpful", "comment":{"invalid":sensitive}}):
                response = await client.put(path, json=body)
                assert response.status_code == 422 and sensitive not in response.text
            assert (await client.get(path)).status_code == 404

    asyncio.run(exercise())
