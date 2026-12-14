"""Playground, history, and request detail views."""
from uuid import UUID

import streamlit as st
from pydantic import ValidationError

from app.schemas.feedback import FeedbackInput
from app.schemas.gateway import GatewayRequest
from app.schemas.history import HistoryQuery, RequestSummary
from app.schemas.request import MAX_PROMPT_LENGTH
from dashboard.api_client import APIClient, APIError


def available(value: object) -> str:
    return "N/A" if value is None else str(value)


def percent(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.1%}"


def milliseconds(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.2f} ms"


def choose_request(request_id: UUID) -> None:
    st.session_state["detail_id"] = str(request_id)
    st.session_state["detail_input"] = str(request_id)
    st.session_state["page"] = "Request details"


def feedback_controls(api: APIClient, request_id: UUID) -> None:
    st.subheader("Was this answer helpful?")
    st.caption("Your rating records satisfaction. The validation result stays separate.")
    try:
        current = api.feedback(request_id)
        with st.container(horizontal=True):
            helpful = st.button("Helpful", key=f"helpful-{request_id}")
            unhelpful = st.button("Unhelpful", key=f"unhelpful-{request_id}")
        if helpful or unhelpful:
            current = api.rate(request_id, FeedbackInput(rating="helpful" if helpful else "unhelpful"))
            st.success("Feedback saved.")
        if current is not None:
            st.text(f"Current rating: {current.rating}")
    except APIError as exc:
        st.error(str(exc))


def playground(api: APIClient) -> None:
    st.title("Prompt playground")
    st.caption("Send one prompt through the gateway. The current answer stays in this browser session.")
    kind = st.selectbox("Answer contract", ["No contract", "Exact text", "JSON object"])
    with st.form("prompt_form"):
        prompt = st.text_area("Prompt", height=150, max_chars=MAX_PROMPT_LENGTH)
        contract = None
        if kind == "Exact text":
            expected = st.text_area("Expected text", max_chars=8000)
            contract = {"kind":"exact_text","expected":expected}
        if kind == "JSON object":
            keys = st.text_input("Required top-level keys", help="Separate keys with commas. Leave blank to check object structure only.")
            contract = {"kind":"json_object","required_keys":[key.strip() for key in keys.split(",") if key.strip()]}
        label = {"mock": "Run simulated request", "real": "Run real request"}.get(
            api.inference_mode, "Run request"
        )
        submitted = st.form_submit_button(label, type="primary")
    if submitted:
        try:
            payload = GatewayRequest.model_validate({"prompt":prompt,"answer_contract":contract})
        except ValidationError:
            st.error("Enter a nonblank prompt and valid contract settings.")
        else:
            try:
                with st.spinner("Waiting for the gateway…"):
                    st.session_state["last_answer"] = api.gateway(payload)
            except APIError as exc:
                st.error(str(exc))

    answer = st.session_state.get("last_answer")
    if answer is None:
        return
    st.subheader("Latest answer")
    st.text(answer.generated_response)
    escalation = answer.escalation
    with st.container(horizontal=True):
        st.metric("Validation", answer.answer_validation.status.value)
        st.metric("Complexity", answer.predicted_complexity.value)
        st.metric("Complexity confidence", percent(answer.classifier_confidence))
        st.metric("Processing time", milliseconds(answer.processing_latency_ms))
    st.caption("Simulated response" if answer.simulated else "Real Ollama response")
    if not answer.simulated:
        input_tokens = answer.input_tokens if answer.input_tokens is not None else "unavailable"
        output_tokens = answer.output_tokens if answer.output_tokens is not None else "unavailable"
        st.text(f"Input tokens: {input_tokens} / Output tokens: {output_tokens}")
        st.text(f"Ollama wall time: {milliseconds(answer.inference_wall_ms)} / "
                f"Server duration: {milliseconds(answer.total_duration_ms)}")
    st.text(f"Request {answer.request_id}")
    st.text(f"Initial model: {escalation.initial_model if escalation else 'N/A'}")
    st.text(f"Returned model: {answer.selected_model}")
    st.text(answer.routing_reason)
    st.text(f"Validation check: {answer.answer_validation.rule} / {answer.answer_validation.reason}")
    if escalation:
        st.text(f"Escalation: {'performed' if escalation.performed else 'not performed'} · {escalation.reason}")
        st.text(f"Inference attempts: {escalation.attempt_count} of {escalation.max_attempts}")
    st.caption("A validation PASS confirms the declared requirement. Factual correctness remains unverified.")
    st.button("Inspect persisted trace", on_click=choose_request, args=(answer.request_id,))
    # Match the backend's eligibility rule using the recorded final attempt association.
    trace = api.detail(answer.request_id)
    if trace.status == "succeeded" and trace.final_attempt_id is not None:
        feedback_controls(api, answer.request_id)


def request_rows(items: list[RequestSummary]) -> list[dict]:
    return [
        {"Request":str(item.request_id),"Created (UTC)":item.created_at.isoformat(),
         "Status":item.status,"Initial model":available(item.initial_model),"Returned model":available(item.final_model),
         "Complexity":available(item.predicted_complexity),"Validation":available(item.final_validation_status),
         "Attempts":item.attempt_count,"Escalated":available(item.escalation_performed),
         "Mode":"Simulated" if item.simulated else "Recorded real"}
        for item in items
    ]


def request_table(items: list[RequestSummary], key: str) -> None:
    if not items:
        st.info("No requests match this view.")
        return
    st.dataframe(request_rows(items),hide_index=True,width="stretch")
    chosen = st.selectbox("Request to inspect", [item.request_id for item in items], key=f"{key}_request")
    st.button("Open request details", key=f"{key}_open", on_click=choose_request, args=(chosen,))


HISTORY_DEFAULTS = {
    "hist_status":"Any","hist_model":"","hist_complexity":"Any","hist_mode":"Any",
    "hist_validation":"Any","hist_escalation":"Any","hist_limit":20,
}


def reset_history() -> None:
    st.session_state.update(HISTORY_DEFAULTS)
    st.session_state["history_offset"] = 0


def history(api: APIClient) -> None:
    st.title("Request history")
    st.caption("Newest first. Offset pages can shift as new requests arrive.")
    with st.expander("Filters and page size", expanded=True):
        a,b,c = st.columns(3)
        status = a.selectbox("Request status", ["Any","pending","succeeded","failed","interrupted"],key="hist_status")
        model = b.text_input("Final response model",key="hist_model",max_chars=256)
        complexity = c.selectbox("Complexity",["Any","simple","medium","complex"],key="hist_complexity")
        mode = a.selectbox("Provenance",["Any","Simulated","Recorded real"],key="hist_mode")
        outcome = b.selectbox("Final validation",["Any","PASS","FAIL","UNVERIFIED"],key="hist_validation")
        escalated = c.selectbox("Escalation performed",["Any","Yes","No"],key="hist_escalation")
        limit = a.selectbox("Page size",[20,10,50,100],key="hist_limit")
        st.button("Reset filters", on_click=reset_history)
    filters = dict(status=None if status=="Any" else status, model=model.strip() or None, limit=limit,
                   predicted_complexity=None if complexity=="Any" else complexity,
                   simulated=None if mode=="Any" else mode=="Simulated",
                   validation_status=None if outcome=="Any" else outcome,
                   escalation_performed=None if escalated=="Any" else escalated=="Yes")
    signature = tuple(filters.items())
    if st.session_state.get("history_filters") != signature:
        st.session_state.update(history_filters=signature, history_offset=0)
    st.button("Refresh history")
    offset = st.session_state["history_offset"]
    page = api.history(HistoryQuery(offset=offset,**filters))
    request_table(page.items, "history")
    with st.container(horizontal=True):
        st.button("Previous",disabled=offset==0,on_click=st.session_state.update,
                  args=({"history_offset":max(0,offset-limit)},))
        st.button("Next",disabled=page.next_offset is None,on_click=st.session_state.update,
                  args=({"history_offset":page.next_offset},))
        st.caption(f"Offset {page.offset} · {len(page.items)} shown")


def details(api: APIClient) -> None:
    st.title("Request details")
    st.caption("History excludes prompts and generated answers, even if the backend stores them.")
    with st.form("trace_lookup"):
        raw = st.text_input("Request UUID",key="detail_input")
        submitted = st.form_submit_button("Load trace")
    if submitted:
        st.session_state["detail_id"] = raw.strip()
    if not st.session_state.get("detail_id"):
        st.info("Enter a request UUID or select a request from history.")
        return
    try:
        request_id = UUID(st.session_state["detail_id"])
    except ValueError:
        st.error("Enter a valid request UUID.")
        return
    item = api.detail(request_id)
    attempts = api.attempts(request_id)
    with st.container(horizontal=True):
        st.metric("Request status", item.status)
        st.metric("Mode", "Simulated" if item.simulated else "Recorded real")
        st.metric("Attempts", item.attempt_count)
        st.metric("Processing time", milliseconds(item.total_latency_ms))
    st.subheader("Routing and selection")
    st.dataframe([
        {"Field":"Created (UTC)","Value":available(item.created_at)},
        {"Field":"Completed (UTC)","Value":available(item.completed_at)},
        {"Field":"Complexity","Value":available(item.predicted_complexity)},
        {"Field":"Complexity confidence","Value":percent(item.complexity_confidence)},
        {"Field":"Classifier","Value":available(item.classifier_version)},
        {"Field":"Initial model","Value":available(item.initial_model)},
        {"Field":"Returned model","Value":available(item.final_model)},
        {"Field":"Routing decision","Value":available(item.routing_reason)},
        {"Field":"Routing policy","Value":available(item.routing_policy_version)},
        {"Field":"Final validation","Value":available(item.final_validation_status)},
        {"Field":"Escalation","Value":available(item.escalation_reason)},
        {"Field":"Escalation policy","Value":available(item.escalation_policy_version)},
        {"Field":"Error type","Value":available(item.error_type)},
    ], hide_index=True)
    st.subheader("Attempt trace")
    if not attempts.items:
        st.info("No attempts recorded for this request.")
    for attempt in attempts.items:
        selected = attempt.attempt_id == item.final_attempt_id
        title = f"Attempt {attempt.attempt_number} · {attempt.status}" + (" · returned answer" if selected else "")
        with st.expander(title,expanded=True):
            st.text(f"{attempt.model_name} · {'Simulated' if attempt.simulated else 'Recorded real'}")
            st.text(f"Validation: {available(attempt.validation_status)} · {available(attempt.validation_reason)}")
            st.text(f"Latency: {milliseconds(attempt.latency_ms)} · Load: {milliseconds(attempt.load_duration_ms)}")
            st.text(f"Input tokens: {available(attempt.prompt_tokens)} · Output tokens: {available(attempt.completion_tokens)}")
            st.text(f"Finish: {available(attempt.finish_reason)} · Truncated: {available(attempt.truncated)}")
            if attempt.error_type:
                st.text(f"Error: {attempt.error_type}")
    if item.escalation_performed and item.initial_model == item.final_model:
        st.info("Escalation ran and the original answer was returned.")
    if item.status == "succeeded" and item.final_attempt_id is not None:
        feedback_controls(api, request_id)
    else:
        st.caption("Feedback is unavailable because the returned attempt is not identified.")
