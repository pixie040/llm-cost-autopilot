import asyncio
from contextlib import asynccontextmanager
import sqlite3
from uuid import UUID, uuid4

import httpx
import pytest

from app.config import Settings
from app.escalation import SMALL, STRONG
from app.gateway import Route, get_mock_client, get_policy
from app.main import create_app
from app.schemas import ModelResponse, RoutingDecision

STAMP = "2026-12-01T00:00:00+00:00"
ONE, TWO, OLD, FAILED, PENDING = (str(UUID(int=i)) for i in range(1, 6))


@pytest.fixture
def app(tmp_path):
    return create_app(Settings(_env_file=None, gateway_database_path=tmp_path/"history.sqlite3",
                               gateway_classifier_dir=tmp_path/"absent", gateway_escalation_enabled=True,
                               gateway_store_prompts=True, gateway_store_responses=True))


@asynccontextmanager
async def connect(app):
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest.fixture
def populated(app):
    repository = app.state.gateway_repository
    repository.database.initialize()
    with repository.database.transaction() as c:
        for key, status, final, simulated, version in [
            (ONE, "succeeded", SMALL, 1, "fixture"),
            (TWO, "succeeded", STRONG, 1, "fixture"),
            (OLD, "succeeded", None, 0, None),
            (FAILED, "failed", None, 1, None),
            (PENDING, "pending", None, 1, "fixture"),
        ]:
            c.execute("""INSERT INTO gateway_requests
                (request_id,created_at,status,selected_model,final_model,simulated,escalation_policy_version,
                 predicted_complexity,prompt,prompt_fingerprint,final_response,error_type,error_message)
                VALUES(?,?,?,?,?,?,?,'simple','private prompt','private hash','private answer',?,?)""",
                (key,STAMP,status,None if key==FAILED else SMALL,final,simulated,version,
                 "private type" if key==FAILED else None, "secret stack trace" if key==FAILED else None))
        for key, number, model, status, validation in [
            (TWO,2,STRONG,"succeeded","PASS"), (TWO,1,SMALL,"succeeded","FAIL"),
            (ONE,1,SMALL,"succeeded","UNVERIFIED"), (OLD,1,SMALL,"succeeded",None),
            (PENDING,1,SMALL,"succeeded","FAIL"), (PENDING,2,STRONG,"pending",None),
        ]:
            c.execute("""INSERT INTO inference_attempts
                (request_id,attempt_number,model_name,started_at,completed_at,status,simulated,validation_status)
                VALUES(?,?,?,?,?,?,?,?)""",
                (key,number,model,STAMP,STAMP if status=="succeeded" else None,status,key!=OLD,validation))
        c.execute("UPDATE gateway_requests SET routing_reason='private prompt', escalation_reason='private escalation' WHERE request_id=?", (TWO,))
        c.execute("""UPDATE inference_attempts SET
            finish_reason='private answer', validation_reason='private prompt',
            validation_rule='private expectation' WHERE request_id=?""", (TWO,))
    return app


def test_empty_pages_and_validation(app):
    async def exercise():
        async with connect(app) as client:
            response = await client.get("/requests")
            assert response.json() == {"items":[],"limit":20,"offset":0,"next_offset":None}
            for query in ("limit=0","limit=101","offset=-1","offset=10001","status=unknown",
                          "simulated=nope","validation_status=maybe","unexpected=1"):
                assert (await client.get("/requests?"+query)).status_code == 422
            for path in (f"/requests/{uuid4()}",f"/requests/{uuid4()}/attempts"):
                assert (await client.get(path)).status_code == 404
            for path in ("/requests/bad","/requests/bad/attempts"):
                assert (await client.get(path)).status_code == 422
    asyncio.run(exercise())


def test_order_pages_and_combined_filters(populated):
    async def exercise():
        async with connect(populated) as client:
            first = (await client.get("/requests?limit=2")).json()
            assert [r["request_id"] for r in first["items"]] == [PENDING,FAILED]
            assert first["next_offset"] == 2
            second = (await client.get("/requests?limit=2&offset=2")).json()
            assert [r["request_id"] for r in second["items"]] == [OLD,TWO]
            assert second["next_offset"] == 4
            last = (await client.get("/requests?limit=2&offset=4")).json()
            assert [r["request_id"] for r in last["items"]] == [ONE]
            assert last["next_offset"] is None
            query = dict(status="succeeded", model=STRONG, simulated="true",
                         validation_status="PASS", escalation_performed="true", predicted_complexity="simple")
            page = (await client.get("/requests", params=query)).json()
            assert [r["request_id"] for r in page["items"]] == [TWO]
            assert page["items"][0]["initial_model"] == SMALL
            assert (await client.get("/requests",params={"model":"' OR 1=1 --"})).json()["items"] == []
            real = (await client.get("/requests?simulated=false")).json()
            assert [r["request_id"] for r in real["items"]] == [OLD]
    asyncio.run(exercise())


def test_trace_and_privacy(populated, monkeypatch):
    def must_not_call(*args, **kwargs):
        raise AssertionError("History must not load the classifier or use inference")

    monkeypatch.setattr("app.gateway.load_classifier", must_not_call)
    populated.dependency_overrides[get_mock_client] = must_not_call

    async def exercise():
        async with connect(populated) as client:
            detail_response = await client.get(f"/requests/{TWO}")
            assert detail_response.status_code == 200
            detail = detail_response.json()
            assert detail["initial_model"] == SMALL and detail["final_model"] == STRONG
            assert detail["final_validation_status"] == "PASS" and detail["escalation_performed"] is True
            assert detail["final_completion_tokens"] is detail["routing_reason"] is detail["escalation_reason"] is None
            attempts = (await client.get(f"/requests/{TWO}/attempts")).json()["items"]
            assert [a["attempt_number"] for a in attempts] == [1,2]
            assert [a["validation_status"] for a in attempts] == ["FAIL","PASS"]
            assert attempts[1]["attempt_id"] == detail["final_attempt_id"]
            assert all(a["finish_reason"] is a["validation_reason"] is a["validation_rule"] is None for a in attempts)
            assert all(a["latency_ms"] is a["load_duration_ms"] is a["truncated"] is None for a in attempts)
            assert len((await client.get(f"/requests/{ONE}/attempts")).json()["items"]) == 1
            past = (await client.get(f"/requests/{OLD}")).json()
            assert past["final_model"] is past["final_validation_status"] is past["escalation_performed"] is None
            assert past["simulated"] is False
            failed = await client.get(f"/requests/{FAILED}")
            assert failed.json()["error_type"] == "unknown_error"
            assert "secret stack trace" not in failed.text
            assert (await client.get(f"/requests/{FAILED}/attempts")).json()["items"] == []
            pending = (await client.get(f"/requests/{PENDING}")).json()
            assert pending["status"] == "pending" and pending["escalation_performed"] is None
            assert pending["attempt_count"] == 2
            page = (await client.get(f"/requests/{TWO}/attempts?limit=1")).json()
            assert page["next_offset"] == 1 and page["items"][0]["attempt_number"] == 1
            assert not {"prompt", "prompt_fingerprint", "final_response", "error_message"} & detail.keys()
            assert all(private not in detail_response.text for private in ("private prompt","private hash","private answer","private escalation"))
    asyncio.run(exercise())


def test_concurrent_gateway_writes_and_reads(app):
    class Policy:
        def route(self, request):
            return Route(RoutingDecision(tier="simple", selected_model=SMALL, reason="fixture"), 1, "fixture")

    class Mock:
        async def generate(self, prompt, model):
            return ModelResponse(model=model,response="ok" if model==STRONG else "other",simulated=True,latency_ms=0)

    app.dependency_overrides[get_policy] = Policy
    app.dependency_overrides[get_mock_client] = Mock

    async def exercise():
        async with connect(app) as client:
            writes = [client.post("/gateway",json={"prompt":"fixture","answer_contract":{
                "kind":"exact_text","expected":"ok"}}) for _ in range(8)]
            reads = [client.get("/requests?limit=2") for _ in range(8)]
            results = await asyncio.gather(*writes,*reads)
            assert all(r.status_code==200 for r in results)
            assert all(len(r.json()["items"])<=2 for r in results[8:])
            for result in results[:8]:
                original = result.json()
                key = original["request_id"]
                detail = (await client.get(f"/requests/{key}")).json()
                assert detail["attempt_count"] == 2
                assert detail["final_model"] == original["selected_model"] == STRONG
                assert detail["final_validation_status"] == "PASS"
    asyncio.run(exercise())


def test_read_connection_closes_and_storage_failure_is_generic(app, monkeypatch):
    from contextlib import contextmanager

    database = app.state.gateway_repository.database
    actual = database.connection
    seen = []

    @contextmanager
    def tracked():
        with actual() as db:
            seen.append(db)
            yield db

    async def exercise():
        async with connect(app) as client:
            monkeypatch.setattr(database,"connection",tracked)
            assert (await client.get("/requests")).status_code == 200
            with pytest.raises(sqlite3.ProgrammingError):
                seen[0].execute("SELECT 1")
            with database.transaction() as db:
                db.execute("DROP TABLE inference_attempts")
            reply = await client.get("/requests")
            assert reply.status_code == 503 and reply.json() == {"detail":"History storage unavailable"}
    asyncio.run(exercise())

def test_attempt_page_holds_snapshot_across_concurrent_finalization(populated, monkeypatch):
    from contextlib import contextmanager

    database = populated.state.gateway_repository.database
    connection = database.connection
    committed = []

    def finish_during_read(statement):
        if "FROM inference_attempts WHERE request_id=" not in statement or committed:
            return
        # A separate connection commits after the history transaction has read the request.
        with connection() as writer, writer:
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("""UPDATE inference_attempts SET status='succeeded',completed_at=?,validation_status='PASS'
                WHERE request_id=? AND attempt_number=2""", (STAMP,PENDING))
            writer.execute("""UPDATE gateway_requests SET status='succeeded',completed_at=?,final_model=?
                WHERE request_id=?""", (STAMP,STRONG,PENDING))
        committed.append(True)

    @contextmanager
    def traced():
        with connection() as db:
            db.set_trace_callback(finish_during_read)
            yield db

    async def exercise():
        async with connect(populated) as client:
            monkeypatch.setattr(database,"connection",traced)
            before = await client.get(f"/requests/{PENDING}/attempts")
            assert committed and before.status_code==200
            assert before.json()["items"][1]["status"] == "pending"
            assert before.json()["items"][1]["validation_status"] is None
            after = await client.get(f"/requests/{PENDING}/attempts")
            assert after.json()["items"][1]["validation_status"] == "PASS"
            detail = (await client.get(f"/requests/{PENDING}")).json()
            assert detail["status"] == "succeeded" and detail["final_validation_status"] == "PASS"
            assert detail["final_attempt_id"] == after.json()["items"][1]["attempt_id"]

    asyncio.run(exercise())


def test_final_model_and_validation_follow_returned_first_answer(populated):
    database = populated.state.gateway_repository.database
    with database.transaction() as writer:
        writer.execute("UPDATE gateway_requests SET final_model=? WHERE request_id=?", (SMALL,TWO))

    async def exercise():
        async with connect(populated) as client:
            detail = (await client.get(f"/requests/{TWO}")).json()
            attempts = (await client.get(f"/requests/{TWO}/attempts")).json()["items"]
            assert detail["final_attempt_id"] == attempts[0]["attempt_id"]
            assert detail["final_validation_status"] == "FAIL" and detail["escalation_performed"] is True
            page = await client.get("/requests",params={"model":SMALL,"validation_status":"FAIL",
                                                       "escalation_performed":"true"})
            assert [row["request_id"] for row in page.json()["items"]] == [TWO]

    asyncio.run(exercise())
