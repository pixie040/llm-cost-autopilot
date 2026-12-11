"""Typed transport checks and Streamlit AppTest against a temporary FastAPI app."""
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.config import Settings
from app.escalation import SMALL, STRONG
from app.gateway import Route, get_mock_client, get_policy
from app.main import create_app
from app.schemas import ModelResponse, RoutingDecision
from app.schemas.gateway import GatewayRequest
from dashboard.api_client import APIClient, APIError

APP = Path(__file__).resolve().parents[1] / "dashboard/streamlit_app.py"


@pytest.mark.parametrize("status", [404,409,422,502,503,504])
def test_backend_errors_hide_detail(status):
    transport = httpx.MockTransport(lambda request: httpx.Response(status,json={"detail":"private path"}))
    with APIClient("http://localhost",transport=transport) as client:
        with pytest.raises(APIError) as err:
            client.gateway(GatewayRequest(prompt="demo"))
    assert err.value.status == status and "private" not in str(err.value)


@pytest.mark.parametrize("failure", [httpx.ConnectError,httpx.ConnectTimeout,httpx.ReadTimeout])
def test_transport_failures_never_retry_gateway(failure):
    requests = []
    def reject(request):
        requests.append(request)
        raise failure("private address",request=request)
    with APIClient("http://localhost",transport=httpx.MockTransport(reject)) as client:
        with pytest.raises(APIError) as err:
            client.gateway(GatewayRequest(prompt="demo"))
    assert len(requests)==1 and requests[0].method=="POST"
    assert "private" not in str(err.value)


def test_response_validation_and_health():
    with APIClient("http://localhost",transport=httpx.MockTransport(
        lambda request:httpx.Response(200,json={"status":"ok"} if request.url.path=="/health" else {"private":"invalid"})
    )) as client:
        assert client.health().status=="ok"
        with pytest.raises(APIError,match="unexpected response"):
            client.detail(UUID(int=1))


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    app = create_app(Settings(_env_file=None,gateway_database_path=tmp_path/"test.sqlite3",
                              gateway_escalation_enabled=True))
    class Policy:
        def route(self, request):
            return Route(RoutingDecision(tier="simple",selected_model=SMALL,reason="test fixture"),.8,"test")
    class Mock:
        async def generate(self,prompt,model):
            text = "accepted" if model==STRONG and prompt != "both fail" else "initial answer"
            return ModelResponse(model=model,response=text,simulated=True,latency_ms=0)
    app.dependency_overrides[get_policy]=Policy
    app.dependency_overrides[get_mock_client]=Mock
    calls = []
    with TestClient(app) as backend:
        def forward(request):
            calls.append((request.method,request.url.path,request.content))
            result = backend.request(request.method,request.url.raw_path.decode(),
                                     content=request.content,headers=request.headers)
            return httpx.Response(result.status_code,content=result.content,headers=result.headers)
        monkeypatch.setattr("dashboard.api_client.APIClient",
                            lambda base: APIClient(base,transport=httpx.MockTransport(forward)))
        yield AppTest.from_file(str(APP),default_timeout=15),calls,backend


def navigate(at, page):
    at.radio(key="page").set_value(page).run()
    assert not at.exception


def click(at, label):
    next(button for button in at.button if button.label==label).click().run()
    assert not at.exception


def gateway_calls(calls):
    return [call for call in calls if call[:2]==("POST","/gateway")]


def test_playground_history_feedback_and_costs(dashboard):
    import json

    at,calls,_ = dashboard
    at.run()
    assert not at.exception
    assert any("No analytics activity" in item.value for item in at.info)
    navigate(at,"Playground")
    next(widget for widget in at.text_area if widget.label=="Prompt").set_value(" ")
    click(at,"Run simulated request")
    assert not gateway_calls(calls)
    next(widget for widget in at.selectbox if widget.label=="Answer contract").set_value("Exact text").run()
    next(widget for widget in at.text_area if widget.label=="Prompt").set_value("escalate")
    next(widget for widget in at.text_area if widget.label=="Expected text").set_value("accepted")
    click(at,"Run simulated request")
    assert json.loads(gateway_calls(calls)[0][2]) == {
        "prompt":"escalate","answer_contract":{"kind":"exact_text","expected":"accepted"}}
    assert "accepted" in [item.value for item in at.text]
    assert any(item.label=="Validation" and item.value=="PASS" for item in at.metric)
    assert any("Inference attempts: 2" in item.value for item in at.text)

    click(at,"Helpful")
    click(at,"Unhelpful")
    assert len([call for call in calls if call[0]=="PUT"])==2
    assert len(gateway_calls(calls))==1
    click(at,"Inspect persisted trace")
    assert any("Attempt 2" in item.label and "returned answer" in item.label for item in at.expander)
    navigate(at,"Request history")
    assert at.dataframe
    at.selectbox(key="hist_validation").set_value("FAIL").run()
    assert any("No requests match" in item.value for item in at.info)
    click(at,"Reset filters")
    assert at.dataframe
    navigate(at,"Playground")
    assert "accepted" in [item.value for item in at.text]
    navigate(at,"Analytics")
    assert any("Feedback: 0 helpful" in item.value and "1 unhelpful" in item.value for item in at.text)
    navigate(at,"Shadow costs")
    assert any(item.label=="Complete estimate" and item.value=="N/A" for item in at.metric)
    assert len(gateway_calls(calls))==1


def test_single_attempt_and_both_failed_trace(dashboard):
    at,calls,_ = dashboard
    at.run()
    navigate(at,"Playground")
    next(widget for widget in at.text_area if widget.label=="Prompt").set_value("single")
    click(at,"Run simulated request")
    assert any(item.label=="Validation" and item.value=="UNVERIFIED" for item in at.metric)
    click(at,"Inspect persisted trace")
    assert sum(item.label.startswith("Attempt ") for item in at.expander)==1
    navigate(at,"Playground")
    next(widget for widget in at.selectbox if widget.label=="Answer contract").set_value("Exact text").run()
    next(widget for widget in at.text_area if widget.label=="Prompt").set_value("both fail")
    next(widget for widget in at.text_area if widget.label=="Expected text").set_value("accepted")
    click(at,"Run simulated request")
    assert "initial answer" in [item.value for item in at.text]
    click(at,"Inspect persisted trace")
    assert any("original answer was returned" in item.value for item in at.info)
    assert any("Attempt 1" in item.label and "returned answer" in item.label for item in at.expander)
    assert len(gateway_calls(calls))==2


def test_offline_dashboard(monkeypatch):
    def offline(request):
        raise httpx.ConnectError("private address",request=request)
    monkeypatch.setattr("dashboard.api_client.APIClient",
                        lambda base:APIClient(base,transport=httpx.MockTransport(offline)))
    at = AppTest.from_file(str(APP)).run()
    assert not at.exception
    assert any("Backend offline" in item.value for item in at.error)
    assert "Connect to the gateway" in [item.value for item in at.title]


def test_history_pagination_and_legacy_metadata(dashboard):
    at,calls,backend = dashboard
    for i in range(11):
        assert backend.post("/gateway",json={"prompt":f"seed {i}"}).status_code==200
    at.run()
    navigate(at,"Request history")
    at.selectbox(key="hist_limit").set_value(10).run()
    assert len(at.dataframe[0].value)==10
    click(at,"Next")
    assert len(at.dataframe[0].value)==1
    assert any("Offset 10" in item.value for item in at.caption)
    click(at,"Previous")
    assert len(at.dataframe[0].value)==10
    with backend.app.state.gateway_repository.database.transaction() as db:
        db.execute("UPDATE gateway_requests SET final_model=NULL WHERE request_id=(SELECT request_id FROM gateway_requests ORDER BY created_at DESC LIMIT 1)")
    click(at,"Refresh history")
    assert "N/A" in list(at.dataframe[0].value["Returned model"])
    assert not gateway_calls(calls)
