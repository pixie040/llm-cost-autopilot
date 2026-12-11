import asyncio

import httpx
import pytest

from app.answer_validation import ExactText, JsonObject, validate_answer
from app.config import Settings
from app.database import Database, M09_SCHEMA, PersistenceError
from app.gateway import Route, get_mock_client, get_policy
from app.llm.mock_client import MockLLMClient
from app.main import create_app
from app.schemas import RoutingDecision


@pytest.mark.parametrize("answer,contract,expected", [
    ("ordinary prose", None, "UNVERIFIED"),
    (" \n", None, "FAIL"),
    ("yes", ExactText(kind="exact_text", expected="yes"), "PASS"),
    ("yes\n", ExactText(kind="exact_text", expected="yes"), "FAIL"),
    ('{"active":false}', JsonObject(kind="json_object", required_keys=["active"]), "PASS"),
    ('{"active":1,"active":2}', JsonObject(kind="json_object"), "FAIL"),
    ('{"active":NaN}', JsonObject(kind="json_object"), "FAIL"),
    ('[]', JsonObject(kind="json_object"), "FAIL"),
    ('{}', JsonObject(kind="json_object", required_keys=["active"]), "FAIL"),
    ('```json\n{}\n```', JsonObject(kind="json_object"), "FAIL"),
])
def test_deterministic_rules(answer, contract, expected):
    assert validate_answer(answer, contract).status == expected


def existing_m09(database):
    with database.transaction() as db:
        for statement in M09_SCHEMA:
            db.execute(statement)
        db.execute("PRAGMA user_version=1")
        db.execute("""INSERT INTO gateway_requests(request_id,created_at,status,simulated)
                      VALUES('old','2026-12-01T00:00:00+00:00','succeeded',1)""")
        db.execute("""INSERT INTO inference_attempts(request_id,attempt_number,model_name,started_at,status,simulated)
                      VALUES('old',1,'fixture','2026-12-01T00:00:00+00:00','succeeded',1)""")


def test_m09_migration(tmp_path):
    database = Database(tmp_path/"existing.sqlite3")
    existing_m09(database)
    database.initialize()
    database.initialize()
    with database.connection() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert tuple(db.execute("SELECT request_id,status FROM gateway_requests").fetchone()) == ("old","succeeded")
        assert tuple(db.execute("SELECT status,validation_status FROM inference_attempts").fetchone()) == ("succeeded",None)


def test_migration_rolls_back_ddl_on_failure(tmp_path):
    database = Database(tmp_path/"conflict.sqlite3")
    existing_m09(database)
    with database.transaction() as db:
        db.execute("ALTER TABLE inference_attempts ADD COLUMN validation_rule TEXT")
    with pytest.raises(PersistenceError):
        database.initialize()
    with database.connection() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert "validation_status" not in {r["name"] for r in db.execute("PRAGMA table_info(inference_attempts)")}
        assert db.execute("SELECT count(*) FROM inference_attempts").fetchone()[0] == 1


def test_concurrent_http_validation_and_atomic_finalization(tmp_path):
    async def exercise():
        app = create_app(Settings(_env_file=None, gateway_database_path=tmp_path/"requests.sqlite3"))
        repository = app.state.gateway_repository
        calls = []

        class Policy:
            def route(self, request):
                return Route(RoutingDecision(tier="simple", selected_model="fixture", reason="fixture"), 1, "v1")

        class CountingMock(MockLLMClient):
            async def generate(self, prompt, model):
                calls.append(prompt)
                return await super().generate(prompt, model)

        app.dependency_overrides[get_policy] = Policy
        app.dependency_overrides[get_mock_client] = CountingMock
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            payloads = [
                {"prompt":"first"},
                {"prompt":"second","answer_contract":{
                    "kind":"exact_text","expected":"[SIMULATED] Sample response for: second"}},
                {"prompt":"third","answer_contract":{"kind":"json_object"}},
            ]
            responses = await asyncio.gather(*(client.post("/gateway", json=p) for p in payloads))
            assert sorted(calls) == ["first","second","third"]
            for response, expected in zip(responses, ("UNVERIFIED","PASS","FAIL"), strict=True):
                assert response.status_code == 200
                body = response.json()
                assert body["simulated"] and body["answer_validation"]["status"] == expected
                key = body["request_id"]
                request = repository.get_request(key)
                attempt, = repository.get_attempts(key)
                assert request["status"] == attempt["status"] == "succeeded"
                assert request["prompt"] is request["prompt_fingerprint"] is request["final_response"] is None
                assert attempt["validation_status"] == expected
            for contract in (
                {"kind":"unknown"},
                {"kind":"exact_text","expected":" \t\n"},
                {"kind":"exact_text","expected":42},
                {"kind":"json_object","required_keys":[42]},
                {"kind":"json_object","unexpected":True},
            ):
                invalid = await client.post("/gateway",json={"prompt":"invalid","answer_contract":contract})
                assert invalid.status_code == 422
            assert "invalid" not in calls
            with repository.database.connection() as db:
                assert db.execute("SELECT count(*) FROM gateway_requests").fetchone()[0] == 3

            with repository.database.transaction() as db:
                db.execute("""CREATE TRIGGER fail_finalization BEFORE UPDATE OF status ON gateway_requests
                              WHEN NEW.status='succeeded' BEGIN SELECT RAISE(ABORT,'fixture'); END""")
            result = await client.post("/gateway", json={"prompt":"rollback"})
            assert result.status_code == 503 and calls.count("rollback") == 1
            key = result.headers["X-Request-ID"]
            assert repository.get_request(key)["status"] == "pending"
            attempt, = repository.get_attempts(key)
            assert attempt["status"] == "pending" and attempt["validation_status"] is None

    asyncio.run(exercise())
