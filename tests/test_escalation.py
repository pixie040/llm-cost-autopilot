import asyncio

import httpx
import pytest

from app.answer_validation import AnswerValidation
from app.config import Settings
from app.escalation import SMALL, STRONG, ExperimentalEscalationPolicy
from app.gateway import Route, get_mock_client, get_policy
from app.llm import InferenceTimeout
from app.main import create_app
from app.schemas import ModelResponse, RoutingDecision


def setup(tmp_path, enabled, initial, answer):
    app = create_app(Settings(_env_file=None, gateway_database_path=tmp_path / "gateway.sqlite3",
                              gateway_escalation_enabled=enabled))
    calls = []

    class Policy:
        def route(self, request):
            return Route(RoutingDecision(tier="simple", selected_model=initial, reason="fixture"), 1, "routing-v1")

    class Client:
        async def generate(self, prompt, model):
            calls.append(model)
            return ModelResponse(model=model, response=await answer(prompt, model), simulated=True, latency_ms=0)

    app.dependency_overrides[get_policy] = Policy
    app.dependency_overrides[get_mock_client] = Client
    return app, calls


async def exchange(app, operation):
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await operation(client)


@pytest.mark.parametrize("enabled,initial,first,second,contract,calls_expected,final,validation,reason", [
    (True, SMALL, "ok", "unused", True, [SMALL], SMALL, "PASS", "validated"),
    (True, SMALL, "bad", "ok", True, [SMALL, STRONG], STRONG, "PASS", "deterministic_validation_failed"),
    (True, SMALL, "bad", "different", True, [SMALL, STRONG], SMALL, "FAIL", "deterministic_validation_failed"),
    (True, STRONG, "unused", "bad", True, [STRONG], STRONG, "FAIL", "ineligible_model"),
    (True, SMALL, "bad", "unused", False, [SMALL], SMALL, "UNVERIFIED", "unverified"),
    (False, SMALL, "bad", "ok", True, [SMALL], SMALL, "FAIL", "disabled"),
    (True, SMALL, "", "ok", False, [SMALL], SMALL, "FAIL", "ineligible_failure"),
])
def test_final_selection(tmp_path, enabled, initial, first, second, contract,
                         calls_expected, final, validation, reason):
    async def answer(prompt, model):
        return first if model == SMALL else second

    app, calls = setup(tmp_path, enabled, initial, answer)
    payload = {"prompt":"test"}
    if contract:
        payload["answer_contract"] = {"kind":"exact_text", "expected":"ok"}

    response = asyncio.run(exchange(app, lambda client: client.post("/gateway", json=payload)))
    assert response.status_code == 200
    body = response.json()
    assert calls == calls_expected
    assert body["simulated"] and body["selected_model"] == final
    assert body["generated_response"] == (first if final == SMALL else second)
    assert body["answer_validation"]["status"] == validation
    info = body["escalation"]
    assert info["performed"] == (len(calls) == 2) and info["reason"] == reason
    assert info["initial_model"] == initial and info["final_model"] == final
    repository = app.state.gateway_repository
    row = repository.get_request(body["request_id"])
    assert row["selected_model"] == initial and row["final_model"] == final
    assert row["status"] == "succeeded" and row["escalation_reason"] == reason
    assert row["prompt"] is row["prompt_fingerprint"] is row["final_response"] is None
    attempts = repository.get_attempts(body["request_id"])
    assert [a["attempt_number"] for a in attempts] == list(range(1,len(calls)+1))
    assert len({a["attempt_id"] for a in attempts}) == len(calls)
    assert {a["request_id"] for a in attempts} == {body["request_id"]}
    assert [a["model_name"] for a in attempts] == calls
    assert [a["validation_status"] for a in attempts] == [
        info["initial_validation_status"],
        *([("PASS" if second == "ok" else "FAIL")] if len(calls) == 2 else []),
    ]
    assert all(a["prompt_tokens"] is a["completion_tokens"] is a["load_duration_ms"] is None for a in attempts)


PAYLOAD = {"prompt":"test","answer_contract":{"kind":"exact_text","expected":"ok"}}


@pytest.mark.parametrize("failure", ["second_inference", "reserve_write", "final_write", "validator"])
def test_errors_are_not_retried(tmp_path, failure, monkeypatch):
    async def answer(prompt, model):
        if model == STRONG and failure == "second_inference":
            raise InferenceTimeout("sensitive exception")
        return "bad" if model == SMALL else "ok"

    app, calls = setup(tmp_path, True, SMALL, answer)
    repo = app.state.gateway_repository
    if failure == "validator":
        def fail(*args):
            raise RuntimeError("sensitive exception")
        monkeypatch.setattr("app.gateway.validate_answer", fail)

    async def post(client):
        if failure in {"reserve_write","final_write"}:
            trigger = {
                "reserve_write": "BEFORE INSERT ON inference_attempts WHEN NEW.attempt_number=2",
                "final_write": "BEFORE UPDATE OF status ON gateway_requests WHEN NEW.status='succeeded'",
            }[failure]
            with repo.database.transaction() as db:
                db.execute(f"CREATE TRIGGER reject_write {trigger} BEGIN SELECT RAISE(ABORT,'fixture'); END")
        return await client.post("/gateway",json=PAYLOAD)

    response = asyncio.run(exchange(app, post))
    assert response.status_code == {"second_inference":504,"reserve_write":503,"final_write":503,"validator":500}[failure]
    assert "sensitive" not in response.text
    key = response.headers["X-Request-ID"]
    rows = repo.get_attempts(key)
    if failure in {"reserve_write","validator"}:
        assert calls == [SMALL]
        assert len(rows) == 1 and rows[0]["validation_status"] is None
        assert rows[0]["status"] == ("pending" if failure == "reserve_write" else "succeeded")
    else:
        assert calls == [SMALL,STRONG]
        assert rows[0]["validation_status"] == "FAIL"
        assert rows[1]["validation_status"] is None
        assert rows[1]["status"] == ("failed" if failure == "second_inference" else "pending")
    assert repo.get_request(key)["status"] == ("pending" if failure.endswith("write") else "failed")


def test_cancellation_and_concurrent_requests(tmp_path):
    async def exercise():
        entered = asyncio.Event()

        async def answer(prompt, model):
            if prompt == "cancel":
                entered.set()
                await asyncio.Future()
            return "bad" if model == SMALL else "ok"

        app, calls = setup(tmp_path, True, SMALL, answer)
        repository = app.state.gateway_repository

        async def post(client):
            cancelled = asyncio.create_task(client.post("/gateway",json=PAYLOAD | {"prompt":"cancel"}))
            await asyncio.wait_for(entered.wait(), 5)
            cancelled.cancel()
            with pytest.raises(asyncio.CancelledError):
                await cancelled
            assert calls == [SMALL]
            replies = await asyncio.gather(*(client.post("/gateway",json=PAYLOAD) for _ in range(8)))
            assert all(r.status_code == 200 for r in replies)
            assert len({r.json()["request_id"] for r in replies}) == 8
            for reply in replies:
                rows = repository.get_attempts(reply.json()["request_id"])
                assert [r["validation_status"] for r in rows] == ["FAIL","PASS"]
            with repository.database.connection() as db:
                assert db.execute("SELECT count(*) FROM gateway_requests WHERE status='pending'").fetchone()[0] == 1
                assert db.execute("SELECT count(*) FROM inference_attempts WHERE status='pending'").fetchone()[0] == 1

        await exchange(app, post)

    asyncio.run(exercise())


def test_policy_rejects_unknown_reason():
    validation = AnswerValidation(status="FAIL",rule="json_object",reason="unknown")
    assert ExperimentalEscalationPolicy(True).decide(SMALL, validation) == "ineligible_failure"

@pytest.mark.parametrize("wrong_model", [True, False])
def test_invalid_adapter_provenance_cannot_escalate(tmp_path, wrong_model):
    async def answer(prompt, model):
        raise AssertionError("Unexpected fallback fixture")

    app, _ = setup(tmp_path, True, SMALL, answer)
    calls = []

    class BadAdapter:
        async def generate(self, prompt, model):
            calls.append(model)
            return ModelResponse(model=STRONG if wrong_model else model, response="bad",
                                 simulated=wrong_model, latency_ms=0)

    app.dependency_overrides[get_mock_client] = BadAdapter
    reply = asyncio.run(exchange(app, lambda client: client.post("/gateway", json=PAYLOAD)))
    assert reply.status_code == 502 and calls == [SMALL]
    repository = app.state.gateway_repository
    key = reply.headers["X-Request-ID"]
    attempt, = repository.get_attempts(key)
    assert attempt["model_name"] == SMALL and attempt["status"] == "failed"
    assert attempt["validation_status"] is None and attempt["error_type"] == "MalformedResponse"
    assert repository.get_request(key)["final_model"] is None
