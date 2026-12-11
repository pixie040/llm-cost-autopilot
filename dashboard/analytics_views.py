"""Analytics views use server-side observations and calculations."""
from datetime import UTC, date, datetime, time, timedelta

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from app.schemas.analytics import AnalyticsQuery, SummaryGroup, TimeseriesQuery
from app.schemas.history import HistoryQuery
from dashboard.api_client import APIClient
from dashboard.trace import available, milliseconds, percent, request_table


def current_query() -> AnalyticsQuery:
    return AnalyticsQuery.model_validate(st.session_state.get("analytics_filters", {"simulated":True}))


def show_window(query: AnalyticsQuery) -> None:
    mode = "Simulated" if query.simulated else "Recorded real"
    st.caption(f"{mode} · {query.start:%Y-%m-%d %H:%M} to {query.end:%Y-%m-%d %H:%M} UTC (end excluded)")


def metrics(group: SummaryGroup) -> None:
    requests = group.requests
    with st.container(horizontal=True):
        st.metric("Requests", requests.total)
        st.metric("Inferences attempted", requests.attempts)
        st.metric("Succeeded", requests.succeeded)
        st.metric("Failed", requests.failed)
    with st.container(horizontal=True):
        st.metric("Escalation rate", percent(requests.escalation_rate),
                  help=f"{requests.escalations}/{requests.requests_with_completed_attempts} requests with completed attempts")
        st.metric("Request p50", milliseconds(group.request_latency.p50_ms),
                  help=f"{group.request_latency.samples} recorded durations")
        st.metric("Feedback coverage", percent(group.feedback.coverage),
                  help=f"{group.feedback.count}/{group.feedback.eligible_answers} eligible answers")
        st.metric("Helpful feedback", percent(group.feedback.helpful_proportion),
                  help=f"{group.feedback.helpful}/{group.feedback.count} ratings")
    st.caption(
        f"Escalations: {requests.escalations}/{requests.requests_with_completed_attempts} · "
        f"Request latency samples: {group.request_latency.samples} · "
        f"Feedback: {group.feedback.count}/{group.feedback.eligible_answers} · "
        f"Helpful: {group.feedback.helpful}/{group.feedback.count}"
    )


def distributions(group: SummaryGroup) -> None:
    models = sorted(group.initial_models.keys() | group.final_models.keys())
    left, right = st.columns(2)
    with left:
        st.subheader("Model distribution")
        if models:
            frame = pd.DataFrame({"Model":models,"Initial":[group.initial_models.get(m,0) for m in models],
                                  "Returned":[group.final_models.get(m,0) for m in models]})
            st.bar_chart(frame, x="Model", y=["Initial","Returned"], stack=False)
        else:
            st.info("No recorded model selections.")
    with right:
        st.subheader("Final validation")
        validation = group.final_validation
        if group.returned_answers:
            frame = pd.DataFrame({"Outcome":["PASS","FAIL","UNVERIFIED","Missing"],
                                  "Count":[validation.passed,validation.failed,validation.unverified,validation.missing]})
            st.bar_chart(frame,x="Outcome",y="Count")
        else:
            st.info("No recorded returned answers.")
        st.caption(f"Coverage {percent(group.validation_coverage)} "
                   f"({group.returned_answers-validation.missing}/{group.returned_answers}); "
                   f"conclusive pass rate {percent(group.conclusive_pass_rate)} "
                   f"({validation.passed}/{validation.passed+validation.failed}).")


def overview(api: APIClient) -> None:
    st.title("Gateway overview")
    st.caption("Request activity, model decisions and feedback from the local gateway.")
    st.button("Refresh overview")
    query = current_query()
    summary = api.summary(query)
    group = summary.groups[0]
    show_window(summary.query)
    metrics(group)
    if group.requests.total == 0:
        st.info("No analytics activity in this window. Submit a prompt in the playground to create a trace.")
    distributions(group)
    costs = api.costs(query)
    st.caption(f"Shadow cost: {costs.groups[0].status}. Open Shadow costs for coverage.")
    st.subheader("Recent requests")
    st.caption("Latest requests for the selected provenance, across all dates.")
    request_table(api.history(HistoryQuery(limit=6,simulated=query.simulated)).items,"overview")


def analytics_filters() -> tuple[AnalyticsQuery, str]:
    saved = st.session_state.get("analytics_filters", {"simulated":True})
    default_end = datetime.now(UTC).date()
    default_start = default_end-timedelta(days=6)
    if saved.get("start") and saved.get("end"):
        default_start = saved["start"].date()
        default_end = saved["end"].date()-timedelta(days=1)
    with st.form("analytics_window"):
        left, middle, right = st.columns(3)
        start = left.date_input("Start date (UTC)",value=default_start)
        end = middle.date_input("Last date (UTC, included)",value=default_end)
        mode = right.selectbox("Analytics provenance",["Simulated","Recorded real"],index=0 if saved["simulated"] else 1)
        initial = left.text_input("Initial model",value=saved.get("initial_model") or "",max_chars=256)
        final = middle.text_input("Returned model",value=saved.get("final_model") or "",max_chars=256)
        statuses = ["Any","pending","succeeded","failed","interrupted"]
        status = right.selectbox("Execution status",statuses,index=statuses.index(saved.get("status") or "Any"))
        tiers = ["Any","simple","medium","complex"]
        complexity = left.selectbox("Predicted complexity",tiers,index=tiers.index(saved.get("predicted_complexity") or "Any"))
        interval = middle.selectbox("Bucket size",["day","hour"],index=0 if st.session_state.get("interval","day")=="day" else 1)
        submitted = st.form_submit_button("Apply window and refresh",type="primary")
    if submitted:
        try:
            candidate = AnalyticsQuery(
                start=datetime.combine(start,time.min,UTC),end=datetime.combine(end+timedelta(days=1),time.min,UTC),
                simulated=mode=="Simulated",initial_model=initial.strip() or None,final_model=final.strip() or None,
                status=None if status=="Any" else status,predicted_complexity=None if complexity=="Any" else complexity,
            )
            st.session_state["analytics_filters"] = candidate.model_dump()
            st.session_state["interval"] = interval
        except (ValidationError, OverflowError):
            st.error("Use a positive UTC date range of no more than 31 days.")
    return current_query(),st.session_state.get("interval","day")


def analytics(api: APIClient) -> None:
    st.title("Analytics")
    query, interval = analytics_filters()
    summary = api.summary(query)
    scores = summary.groups[0]
    show_window(summary.query)
    metrics(scores)
    data = api.timeseries(TimeseriesQuery(**query.model_dump(),interval=interval))
    st.subheader("Request volume")
    if data.buckets:
        points = pd.DataFrame([{"UTC":row.bucket_start,"Requests":row.requests,"Succeeded":row.succeeded,
                                "Failed":row.failed} for row in data.buckets])
        st.line_chart(points,x="UTC",y=["Requests","Succeeded","Failed"])
    else:
        st.info("No activity in this UTC window.")
    distributions(scores)
    model_data = api.models(query).models
    st.subheader("Inference attempts by model")
    if any(row.attempts for row in model_data):
        st.bar_chart(pd.DataFrame([{"Model":row.model,"Attempts":row.attempts} for row in model_data]),x="Model",y="Attempts")
    else:
        st.info("No attempt measurements.")
    st.dataframe([{"Model":row.model,"Attempts":row.attempts,"Latency samples":row.latency.samples,
                   "Attempt p95":milliseconds(row.latency.p95_ms),"Input tokens":available(row.input_tokens),
                   "Output tokens":available(row.output_tokens)} for row in model_data],hide_index=True)
    st.subheader("Latency and outcomes")
    st.dataframe([{"Population":name,"Samples":value.samples,"Mean":milliseconds(value.mean_ms),
                   "p50":milliseconds(value.p50_ms),"p95":milliseconds(value.p95_ms),
                   "Min":milliseconds(value.min_ms),"Max":milliseconds(value.max_ms)}
                  for name,value in [("Requests",scores.request_latency),("Attempts",scores.attempt_latency)]],hide_index=True)
    st.text(f"Contract recovery: {percent(scores.recovery_rate)} ({scores.contract_recoveries}/{scores.recovery_eligible})")
    st.text(f"Feedback: {scores.feedback.helpful} helpful · {scores.feedback.unhelpful} unhelpful")
    st.caption("Contract recovery measures the declared check. Feedback records user-reported helpfulness.")


def costs(api: APIClient) -> None:
    st.title("Shadow costs")
    st.caption("These estimates use hypothetical rates. Local Ollama inference carries no automatic API token charge.")
    st.button("Refresh shadow costs")
    result = api.costs(current_query())
    show_window(result.query)
    group = result.groups[0]
    st.text(f"Pricing configuration: {available(result.pricing_version)} · Currency: {available(result.currency)}")
    with st.container(horizontal=True):
        st.metric("Complete estimate", "N/A" if group.complete_total is None else f"{result.currency} {group.complete_total:f}")
        st.metric("Attempt coverage", percent(group.attempt_coverage))
        st.metric("Estimated attempts", f"{group.estimated_attempts}/{group.attempts}")
    if group.status=="unavailable":
        st.info("Estimate unavailable. A completed attempt needs both recorded token counts and configured rates.")
    elif group.status=="partial":
        st.warning(f"Partial subtotal for eligible attempts only: {result.currency} {group.estimated_subtotal:f}")
    st.text(f"Excluded attempts: {group.excluded_attempts} · Missing usage: {group.missing_usage_attempts} · Missing rate: {group.missing_rate_attempts}")
    st.text(f"Fully estimated requests: {group.fully_estimated_requests}/{group.requests_with_attempts}")
    st.subheader("Always-stronger comparison")
    st.info("Unavailable · Approved paired benchmark evidence is required to estimate savings.")
    st.caption("Set the shared UTC filters in Analytics. The backend calculates and rounds estimates.")
