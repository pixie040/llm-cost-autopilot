"""Streamlit entry point. Each run creates one short-lived HTTP client."""
import streamlit as st

from dashboard.analytics_views import analytics, costs, overview
from dashboard.api_client import APIClient, APIError
from dashboard.config import backend_url
from dashboard.trace import details, history, playground


def about() -> None:
    st.title("About Autopilot")
    st.markdown(
        "LLM Cost Autopilot explores how a local gateway can inspect prompts, "
        "select a model, and measure its behavior before making routing or cost claims."
    )
    st.code(
        "Streamlit → FastAPI → M05 complexity prediction → experimental routing\n"
        "                                ↓\n"
        "              Mock or Ollama answer → validation → optional escalation\n"
        "                                ↓\n"
        "           SQLite requests, attempts and feedback → history + analytics",
        language=None,
    )
    st.subheader("How to read the results")
    st.markdown(
        "- The gateway defaults to mock inference and supports opt-in local Ollama. The classifier predicts complexity. "
        "Suitability-based routing awaits paired capability evidence.\n"
        "- Validation assesses the declared text or JSON requirement. User ratings describe helpfulness.\n"
        "- Shadow costs use hypothetical rates and recorded token counts. Actual savings remain unverified.\n"
        "- The local API has no authentication. Keep both services on loopback."
    )
    st.caption("Python · Streamlit · FastAPI · Pydantic · scikit-learn · SQLite")


PAGES = {
    "Overview": overview,
    "Playground": playground,
    "Request history": history,
    "Request details": details,
    "Analytics": analytics,
    "Shadow costs": costs,
    "About": about,
}


def main() -> None:
    st.set_page_config(page_title="LLM Cost Autopilot",page_icon="◈",layout="wide")
    with st.sidebar:
        st.header("LLM Cost Autopilot")
        destination = st.radio("Navigate",list(PAGES),key="page")
        connection = st.empty()
        mode_indicator = st.empty()
        st.caption("Routing: experimental · capability pilot pending")
        escalation_indicator = st.empty()
        st.button("Check connection")

    try:
        base = backend_url()
    except ValueError:
        connection.error("Invalid backend address")
        st.error("Set DASHBOARD_API_BASE_URL to a valid HTTP origin and restart Streamlit.")
        return
    with APIClient(base) as api:
        try:
            api.health()
        except APIError:
            connection.error("Backend offline")
            if destination == "About":
                about()
            else:
                st.title("Connect to the gateway")
                st.info("Start FastAPI on loopback, then use Check connection in the sidebar.")
                st.code(".\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000",
                        language="powershell")
                st.caption("For a different origin, set DASHBOARD_API_BASE_URL before launching Streamlit.")
            return
        connection.success("Backend connected")
        try:
            status = api.status()
        except APIError:
            mode_indicator.caption("Gateway mode: unavailable")
        else:
            mode_indicator.caption(f"Gateway mode: {status.inference_mode}")
            escalation_indicator.caption(f"Escalation enabled: {status.escalation_enabled}")
        if destination == "About":
            about()
            return
        with st.spinner("Reading gateway data…"):
            try:
                PAGES[destination](api)
            except APIError as exc:
                st.error(str(exc))


if __name__ == "__main__":
    main()
