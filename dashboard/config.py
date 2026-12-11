"""Backend address for local dashboard development."""
import os
from urllib.parse import urlsplit


def backend_url() -> str:
    value = os.getenv("DASHBOARD_API_BASE_URL","http://127.0.0.1:8000").strip()
    parts = urlsplit(value)
    if (parts.scheme not in {"http","https"} or not parts.hostname or parts.username or parts.password
            or parts.query or parts.fragment or parts.path.rstrip("/")):
        raise ValueError("Set DASHBOARD_API_BASE_URL to the backend origin, such as http://127.0.0.1:8000.")
    if parts.port == 0:
        raise ValueError("Use a valid backend port.")
    return value.rstrip("/")
