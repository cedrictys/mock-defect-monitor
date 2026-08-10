"""Client for a legacy bug-tracker API that uses session/cookie auth.

This module exists to demonstrate a second, quite different integration style
from ``dashboard_client``: a form-login endpoint that sets a session cookie,
transparent re-authentication when the session expires (HTTP 401), and a
long-lived reusable client. It is not on the critical path of the report — it
backs the optional per-incident detail lookups.
"""
import os
import ssl
import logging
from typing import Any
from urllib.parse import urlencode

import httpx

logger = logging.getLogger(__name__)

TRACKER_BASE = os.environ.get("TRACKER_BASE_URL", "http://127.0.0.1:8765")
TRACKER_USER = os.environ.get("TRACKER_USER", "demo.user")
TRACKER_PASS = os.environ.get("TRACKER_PASS", "demo-pass")
TIMEOUT = 30.0

_http: httpx.Client | None = None
_authenticated = False


def _ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _client() -> httpx.Client:
    global _http
    if _http is None:
        verify = _ssl_context() if TRACKER_BASE.startswith("https") else False
        _http = httpx.Client(verify=verify, timeout=TIMEOUT, follow_redirects=True)
    return _http


def _login() -> None:
    global _authenticated
    if _authenticated:
        return
    resp = _client().post(
        f"{TRACKER_BASE}/login",
        data={"username": TRACKER_USER, "password": TRACKER_PASS},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    if resp.status_code not in (200, 302):
        raise RuntimeError(f"Tracker login failed: HTTP {resp.status_code}")
    _authenticated = True
    logger.debug("Tracker session authenticated")


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    """GET with transparent re-auth: a 401 clears the session and retries once."""
    global _authenticated
    _login()
    url = f"{TRACKER_BASE}/api/v1{path}"
    if params:
        url = f"{url}?{urlencode(params)}"
    resp = _client().get(url)
    if resp.status_code == 401:
        _authenticated = False
        _login()
        resp = _client().get(url)
    resp.raise_for_status()
    return resp.json()


def get_incident(inc_id: str | int) -> dict:
    """Fetch full detail for a single incident."""
    return _get(f"/incidents/{inc_id}")


def search(state: str | None = None, assigned_to: str | None = None,
           max_results: int = 100) -> list[dict]:
    """Search incidents by state / assignee."""
    params: dict[str, Any] = {"max": max_results}
    if state:
        params["state"] = state
    if assigned_to:
        params["assigned_to"] = assigned_to
    data = _get("/incidents", params)
    incidents = data.get("incidents", data) if isinstance(data, dict) else data
    return incidents if isinstance(incidents, list) else []
