"""Synthetic demo portal endpoint tests (real HTTP against the live app)."""
from __future__ import annotations

import httpx

SID = "SESS-8891"


def test_portal_page_served(live_server):
    r = httpx.get(f"{live_server}/demo/portal.html")
    assert r.status_code == 200
    assert "__civicflow_done" in r.text
    assert "SYNTHETIC" in r.text


def test_frontend_served(live_server):
    r = httpx.get(f"{live_server}/")
    assert r.status_code == 200
    assert "CIVICFLOW" in r.text


def test_session_endpoint(live_server):
    r = httpx.post(f"{live_server}/demo-api/session", json={})
    assert r.status_code == 200
    assert r.json()["session_id"] == SID


def test_search_returns_case(live_server):
    r = httpx.get(
        f"{live_server}/demo-api/cases/search",
        params={"case_number": "WP-2026-1042", "sid": SID},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["count"] >= 1
    assert data["results"][0]["case_id"] == "CASE-1042"


def test_case_details(live_server):
    r = httpx.get(f"{live_server}/demo-api/cases/CASE-1042", params={"sid": SID})
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "Pending"
    assert data["parties"]["petitioner"] == "Example Petitioner"


def test_case_history(live_server):
    r = httpx.get(f"{live_server}/demo-api/cases/CASE-1042/history", params={"sid": SID})
    assert r.status_code == 200
    assert r.json()["hearings"][0]["purpose"] == "Preliminary Hearing"


def test_latest_order(live_server):
    r = httpx.get(f"{live_server}/demo-api/cases/CASE-1042/orders/latest", params={"sid": SID})
    assert r.status_code == 200
    data = r.json()
    assert data["order_id"] == "ORDER-77"
    assert data["case_id"] == "CASE-1042"


def test_file_note_post(live_server):
    r = httpx.post(
        f"{live_server}/demo-api/cases/CASE-1042/notes",
        params={"sid": SID},
        json={"case_id": "CASE-1042", "order_id": "ORDER-77", "note": "hello", "author": "tester"},
    )
    assert r.status_code == 200
    assert r.json()["saved"] is True


def test_session_required(live_server):
    r = httpx.get(f"{live_server}/demo-api/cases/CASE-1042")
    assert r.status_code == 401


def test_wrong_session_rejected(live_server):
    r = httpx.get(f"{live_server}/demo-api/cases/CASE-1042", params={"sid": "nope"})
    assert r.status_code == 401


def test_note_payload_validated(live_server):
    r = httpx.post(
        f"{live_server}/demo-api/cases/CASE-1042/notes",
        params={"sid": SID},
        json={"case_id": "CASE-1042", "order_id": "ORDER-0", "note": "x", "author": "y"},
    )
    assert r.status_code == 409


def test_unknown_case_404(live_server):
    r = httpx.get(f"{live_server}/demo-api/cases/CASE-0000", params={"sid": SID})
    assert r.status_code == 404
