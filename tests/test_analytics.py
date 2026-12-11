import asyncio
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
import sqlite3
from uuid import UUID

import httpx
import pytest

from app.config import Settings
from app.escalation import SMALL, STRONG
from app.gateway import Route, get_mock_client, get_policy
from app.main import create_app
from app.schemas import ModelResponse, RoutingDecision

START = "2026-12-01T00:00:00+00:00"
NEXT_HOUR = "2026-12-01T01:00:00+00:00"
END = "2026-12-02T00:00:00+00:00"
FILTER = {"start": START, "end": END}
KEYS = {i: str(UUID(int=i)) for i in range(1, 12)}


def make_app(tmp_path: Path, pricing: Path | None = None):
    return create_app(Settings(_env_file=None, gateway_database_path=tmp_path/"analytics.sqlite3",
                               gateway_classifier_dir=tmp_path/"absent",
                               gateway_shadow_pricing_path=pricing))


@asynccontextmanager
async def connect(app):
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


def request(db, key, *, final=None, status="succeeded", simulated=True, time=START,
            initial=SMALL, latency=None, escalation=False, complexity="simple"):
    db.execute(
        """INSERT INTO gateway_requests
        (request_id,created_at,completed_at,status,selected_model,final_model,simulated,total_latency_ms,
         escalation_reason,predicted_complexity,prompt,final_response,prompt_fingerprint,error_message)
        VALUES(?,?,?,?,?,?,?,?,?,?,'private prompt','private response','private fingerprint','private error')""",
        (KEYS[key],time,None if status=="pending" else time,status,initial,final,simulated,latency,
         "deterministic_validation_failed" if escalation else None,complexity),
    )


def attempt(db, key, number=1, *, model=SMALL, validation=None, status="succeeded", simulated=True,
            usage=(None,None), latency=None):
    db.execute(
        """INSERT INTO inference_attempts
        (request_id,attempt_number,model_name,started_at,completed_at,status,simulated,
         latency_ms,validation_status,prompt_tokens,completion_tokens)
        VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (KEYS[key],number,model,START,None if status=="pending" else START,status,simulated,latency,validation,*usage),
    )


def demo_rows(app):
    with app.state.gateway_repository.database.transaction() as db:
        request(db,1,final=SMALL,latency=0)
        attempt(db,1,validation="PASS",latency=2)
        request(db,2,final=STRONG,latency=10,escalation=True)
        attempt(db,2,validation="FAIL",latency=4)
        attempt(db,2,2,model=STRONG,validation="PASS",latency=6)
        request(db,3,final=SMALL,latency=20,escalation=True,time=NEXT_HOUR)
        attempt(db,3,validation="FAIL")
        attempt(db,3,2,model=STRONG,validation="FAIL")
        request(db,4,final=SMALL,latency=30,time=NEXT_HOUR)
        attempt(db,4,validation="UNVERIFIED")
        request(db,5,initial=None,status="failed",latency=40,complexity=None)
        request(db,6,status="pending",escalation=True)
        attempt(db,6,validation="FAIL")
        attempt(db,6,2,model=STRONG,status="pending")
        request(db,7)
        attempt(db,7)
        request(db,8,final=STRONG,initial=STRONG,simulated=False,latency=80)
        attempt(db,8,model=STRONG,simulated=False,validation="PASS",usage=(123,45),latency=70)
        request(db,9,time=END)


def test_empty_and_invalid_filters(tmp_path):
    app = make_app(tmp_path)
    async def exercise():
        async with connect(app) as client:
            response = await client.get("/analytics/summary",params=FILTER)
            assert response.status_code == 200, response.text
            for group in response.json()["groups"]:
                assert group["requests"]["total"] == 0
                assert group["requests"]["average_attempts"] is group["requests"]["escalation_rate"] is None
                assert group["request_latency"]["mean_ms"] is None
                assert group["conclusive_pass_rate"] is group["feedback"]["coverage"] is None
            assert (await client.get("/analytics/timeseries",params=FILTER)).json()["buckets"] == []
            for query in (
                {"start":"2026-12-01T12:00:00"}, {"start":"100000"},
                {"start":END,"end":START}, {"start":START,"end":"2027-01-02T00:00:00Z"},
                {"status":"anything"}, {"simulated":"maybe"}, {"unexpected":"1"},
            ):
                assert (await client.get("/analytics/summary",params=query)).status_code == 422
            assert (await client.get("/analytics/timeseries",params={"interval":"month"})).status_code == 422
    asyncio.run(exercise())


def test_mixed_summary_models_time_and_feedback(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    def forbidden(*args):
        raise AssertionError("Analytics must not call inference")
    monkeypatch.setattr("app.gateway.load_classifier",forbidden)
    app.dependency_overrides[get_mock_client] = forbidden

    async def exercise():
        async with connect(app) as client:
            demo_rows(app)
            feedback = f"/requests/{KEYS[2]}/feedback"
            assert (await client.put(feedback,json={"rating":"unhelpful"})).status_code == 201
            assert (await client.put(feedback,json={"rating":"helpful"})).status_code == 200
            assert (await client.put(f"/requests/{KEYS[3]}/feedback",json={"rating":"unhelpful"})).status_code == 201
            response = await client.get("/analytics/summary",params=FILTER)
            assert response.status_code == 200, response.text
            assert "private" not in response.text
            real, sim = response.json()["groups"]
            assert real["requests"]["total"] == 1 and real["attempt_latency"]["mean_ms"] == 70
            req = sim["requests"]
            assert (req["total"],req["completed"],req["succeeded"],req["failed"],req["pending"]) == (7,6,5,1,1)
            assert (req["attempts"],req["requests_with_attempts"],req["single_attempt"],req["two_attempts"]) == (9,6,3,3)
            assert req["average_attempts"] == 1.5 and req["escalation_rate"] == pytest.approx(2/6)
            assert sim["initial_models"] == {SMALL:6} and sim["final_models"] == {SMALL:3,STRONG:1}
            assert sim["attempt_validation"] == dict(passed=2,failed=4,unverified=1,missing=1)
            assert sim["final_validation"] == dict(passed=2,failed=1,unverified=1,missing=0)
            assert sim["before_escalation"]["failed"] == 2 and sim["after_escalation"]["passed"] == 1
            assert sim["recovery_eligible"] == 2 and sim["contract_recoveries"] == 1
            assert sim["recovery_rate"] == .5 and sim["conclusive_pass_rate"] == pytest.approx(2/3)
            latency = sim["request_latency"]
            assert latency == dict(samples=5,mean_ms=20,p50_ms=20,p95_ms=40,min_ms=0,max_ms=40)
            assert sim["feedback"]["coverage"] == .5 and sim["feedback"]["helpful_proportion"] == .5
            assert sim["feedback"]["count"] == 2
            assert {r["value"]:r["helpful"] for r in sim["feedback"]["by_final_model"]} == {SMALL:0,STRONG:1}

            model_response = await client.get("/analytics/models",params=FILTER)
            assert model_response.status_code == 200, model_response.text
            by_key = {(row["simulated"],row["model"]):row for row in model_response.json()["models"]}
            model = by_key[True,STRONG]
            assert (model["attempts"],model["initial_routes"],model["final_responses"]) == (3,0,1)
            assert model["input_tokens"] is None and model["input_samples"] == 0
            assert model["feedback"] == dict(count=1,helpful=1,unhelpful=0)
            assert by_key[False,STRONG]["input_tokens"] == 123

            selected = FILTER | {"simulated":"true","final_model":STRONG,"initial_model":SMALL,
                                 "status":"succeeded","predicted_complexity":"simple"}
            result = (await client.get("/analytics/summary",params=selected)).json()["groups"]
            assert len(result) == 1 and result[0]["requests"]["total"] == 1
            assert result[0]["requests"]["attempts"] == 2
            assert (await client.get("/analytics/summary",params=FILTER | {
                "initial_model":"' OR 1=1 --"})).json()["groups"][1]["requests"]["total"] == 0
            series = (await client.get("/analytics/timeseries",params={
                "start":"2026-12-01T05:30:00+05:30","end":END,"interval":"hour","simulated":"true"
            })).json()["buckets"]
            assert [p["bucket_start"] for p in series] == ["2026-12-01T00:00:00Z","2026-12-01T01:00:00Z"]
            assert [p["requests"] for p in series] == [5,2]
            assert sum(p["feedback"] for p in series) == 2
            assert (await client.get("/analytics/timeseries",params=FILTER)).json()["buckets"][1]["requests"] == 7
    asyncio.run(exercise())


def test_synthetic_shadow_costs_and_exclusions(tmp_path):
    path = tmp_path/"pricing.json"
    path.write_text('{"version":"synthetic-test","currency":"USD","rates":{'
                    f'"{SMALL}":{{"input_per_million":"0.01","output_per_million":"2.35"}},'
                    f'"{STRONG}":{{"input_per_million":"0.01","output_per_million":"1.18"}}'
                    '}}',encoding="utf8")
    app = make_app(tmp_path,path)
    async def exercise():
        async with connect(app) as client:
            with app.state.gateway_repository.database.transaction() as db:
                request(db,1,final=STRONG,escalation=True)
                attempt(db,1,usage=(1,3))
                attempt(db,1,2,model=STRONG,usage=(2,5))
                request(db,2,final=SMALL)
                attempt(db,2,usage=(1,None))
                request(db,3,final="unpriced")
                attempt(db,3,model="unpriced",usage=(0,1))
                request(db,4,status="pending")
                attempt(db,4,status="pending")
                request(db,5,simulated=False,final=SMALL)
                attempt(db,5,simulated=False,usage=(1,0))
            result = await client.get("/analytics/costs",params=FILTER)
            assert result.status_code == 200, result.text
            real,sim = result.json()["groups"]
            assert real["complete_total"] == "1E-8" and real["status"] == "complete"
            assert sim["status"] == "partial" and sim["complete_total"] is None
            assert sim["estimated_subtotal"] == "0.00001298"
            assert (sim["attempts"],sim["completed_attempts"],sim["estimated_attempts"],sim["excluded_attempts"]) == (5,4,2,3)
            assert sim["fully_estimated_requests"] == 1 and sim["attempt_coverage"] == .4
            assert sim["missing_usage_attempts"] == sim["missing_rate_attempts"] == 1
            assert result.json()["counterfactual"]["savings_percentage"] is None
            path.write_text('{"invalid":"private path"}',encoding="utf8")
            invalid = await client.get("/analytics/costs",params=FILTER)
            assert invalid.status_code == 503 and "private" not in invalid.text
    asyncio.run(exercise())


def test_missing_pricing_and_snapshot_closure(tmp_path, monkeypatch):
    app = make_app(tmp_path)
    db = app.state.gateway_repository.database
    actual = db.connection
    seen = []
    committed = []

    @contextmanager
    def observed():
        with actual() as connection:
            seen.append(connection)
            def trace(statement):
                if "FROM ranked GROUP BY" in statement and not committed:
                    with actual() as writer, writer:
                        writer.execute("BEGIN IMMEDIATE")
                        request(writer,2,final=SMALL,latency=9)
                    committed.append(True)
            connection.set_trace_callback(trace)
            yield connection

    async def exercise():
        async with connect(app) as client:
            with db.transaction() as writer:
                request(writer,1,final=SMALL,latency=3)
                attempt(writer,1,usage=(45,12))
            monkeypatch.setattr(db,"connection",observed)
            result = await client.get("/analytics/summary",params=FILTER)
            assert committed
            sim = result.json()["groups"][1]
            assert sim["requests"]["total"] == sim["request_latency"]["samples"] == 1
            with pytest.raises(sqlite3.ProgrammingError):
                seen[0].execute("SELECT 1")
            again = (await client.get("/analytics/summary",params=FILTER)).json()["groups"][1]
            assert again["requests"]["total"] == 2 and again["request_latency"]["p50_ms"] == 6
            prices = (await client.get("/analytics/costs",params=FILTER)).json()
            assert prices["pricing_version"] is None and prices["counterfactual"]["status"] == "unavailable"
            assert prices["groups"][1]["complete_total"] is None
            assert prices["groups"][1]["missing_rate_attempts"] == 1
    asyncio.run(exercise())


def test_live_gateway_writes_and_analytics_reads_share_database(tmp_path):
    app = make_app(tmp_path)
    class Policy:
        def route(self, request):
            return Route(RoutingDecision(tier="simple",selected_model=SMALL,reason="test"),1,"test")
    class Mock:
        async def generate(self,prompt,model):
            return ModelResponse(model=model,response="fixture",simulated=True,latency_ms=0)
    app.dependency_overrides[get_policy] = Policy
    app.dependency_overrides[get_mock_client] = Mock
    async def exercise():
        async with connect(app) as client:
            results = await asyncio.gather(
                *(client.post("/gateway",json={"prompt":"fixture"}) for _ in range(6)),
                *(client.get("/analytics/summary") for _ in range(6)),
            )
            assert all(r.status_code == 200 for r in results)
            sim = (await client.get("/analytics/summary")).json()["groups"][1]
            assert sim["requests"]["total"] == sim["requests"]["attempts"] == 6
            assert sim["final_validation"]["unverified"] == 6 and sim["conclusive_pass_rate"] is None
    asyncio.run(exercise())

def test_rounding_and_historical_validation_coverage(tmp_path):
    path = tmp_path/"synthetic-rates.json"
    path.write_text('{"version":"rounding-fixture","currency":"USD","rates":{'
                    f'"{SMALL}":{{"input_per_million":"0.005","output_per_million":"0"}}'
                    '}}',encoding="utf8")
    app = make_app(tmp_path,path)

    async def exercise():
        async with connect(app) as client:
            with app.state.gateway_repository.database.transaction() as db:
                request(db,1,final=SMALL,latency=0)
                attempt(db,1,usage=(1,0))
                request(db,2,final=SMALL,latency=2,simulated=False)
                attempt(db,2,simulated=False,usage=(3,0),validation="PASS")
            summary = (await client.get("/analytics/summary",params=FILTER)).json()
            assert summary["groups"][1]["final_validation"]["missing"] == 1
            assert summary["groups"][1]["validation_coverage"] == 0
            assert summary["groups"][1]["conclusive_pass_rate"] is None
            costs = (await client.get("/analytics/costs",params=FILTER)).json()["groups"]
            # Half-even at eight places: 0.000000005 -> 0 and 0.000000015 -> 0.00000002.
            from decimal import Decimal
            assert Decimal(costs[1]["complete_total"]) == Decimal(0)
            assert Decimal(costs[0]["complete_total"]) == Decimal("0.00000002")
    asyncio.run(exercise())

@pytest.mark.parametrize("rate_json", [
    '{"version":"v","currency":"USD","rates":{"fixture":{"input_per_million":1,"input_per_million":2,"output_per_million":1}}}',
    '{"version":"v","currency":"USD","rates":{"fixture":{"input_per_million":1,"output_per_million":1}," fixture":{"input_per_million":2,"output_per_million":1}}}',
])
def test_ambiguous_pricing_keys_are_rejected(tmp_path, rate_json):
    path = tmp_path / "invalid-pricing.json"
    path.write_text(rate_json,encoding="utf8")
    app = make_app(tmp_path,path)

    async def exercise():
        async with connect(app) as client:
            reply = await client.get("/analytics/costs",params=FILTER)
            assert reply.status_code == 503
            assert reply.json() == {"detail":"Shadow pricing configuration unavailable"}
            assert (await client.get("/analytics/models",params=FILTER)).status_code == 200
    asyncio.run(exercise())


def test_invalid_usage_is_excluded_and_second_timeout_is_not_recovery(tmp_path):
    path = tmp_path / "pricing.json"
    path.write_text('{"version":"fixture","currency":"USD","rates":{'
                    f'"{SMALL}":{{"input_per_million":1,"output_per_million":2}}'
                    '}}',encoding="utf8")
    app = make_app(tmp_path,path)

    async def exercise():
        async with connect(app) as client:
            with app.state.gateway_repository.database.transaction() as db:
                request(db,1,status="failed",escalation=True)
                attempt(db,1,validation="FAIL",usage=(1.25,4))
                attempt(db,1,2,model=STRONG,status="failed")
                request(db,2,final=SMALL)
                attempt(db,2,validation="PASS",usage=(5,"unknown"))
            observed = FILTER | {"simulated":"true"}
            data = (await client.get("/analytics/summary",params=observed)).json()["groups"][0]
            assert data["requests"]["escalations"] == 1
            assert data["recovery_eligible"] == 1 and data["contract_recoveries"] == 0
            assert data["recovery_rate"] == 0 and data["after_escalation"]["missing"] == 1
            response = await client.get("/analytics/models",params=observed)
            assert response.status_code == 200
            model = next(row for row in response.json()["models"] if row["model"] == SMALL)
            assert (model["input_tokens"],model["input_samples"]) == (5,1)
            assert (model["output_tokens"],model["output_samples"]) == (4,1)
            costs = (await client.get("/analytics/costs",params=observed)).json()["groups"][0]
            assert costs["missing_usage_attempts"] == costs["excluded_attempts"] == 3
            assert costs["estimated_subtotal"] is costs["complete_total"] is None
    asyncio.run(exercise())
