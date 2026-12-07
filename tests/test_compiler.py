"""Tests for HTTPX client generation, skip propagation and end-to-end replay."""
from __future__ import annotations

from app.compiler.httpx_generator import generate_client
from app.inference.dependency import infer_dependencies
from app.inference.lineage import build_templates
from app.inference.workflow_graph import build_graph
from tests.util import make_trace


def _compile(traces, filename="test_client.py"):
    templates = build_templates(traces)
    deps = infer_dependencies(traces, templates)
    graph = build_graph("test", traces, deps, templates)
    return generate_client(traces, graph, deps, "test", filename=filename)


def test_generated_client_has_evidence_bindings_and_is_valid_python():
    traces = [
        make_trace(1, "POST", "http://local/api/session", {"session_id": "SESS-8891"}),
        make_trace(2, "GET", "http://local/api/items?sid=SESS-8891",
                   {"items": [{"item_id": "ITEM-1"}], "count": 1}),
        make_trace(3, "GET", "http://local/api/items/ITEM-1?sid=SESS-8891",
                   {"item_id": "ITEM-1", "status": "ok"}),
    ]
    client = _compile(traces)

    assert client.operations == [
        "POST /api/session",
        "GET /api/items",
        "GET /api/items/{item_id}",
    ]
    assert "def run(" in client.code
    assert "SKIPPED_OPERATIONS" in client.code
    assert "EXPECTED_KEYS" in client.code
    assert any(b["param"] == "sid" for b in client.bindings)
    assert any(b["param"] == "item_id" and b["source_path"] == "$.items[0].item_id"
               for b in client.bindings)
    # Generated source must be syntactically valid Python.
    compile(client.code, client.filename, "exec")


def test_ambiguous_destination_is_skipped_not_guessed():
    traces = [
        make_trace(1, "GET", "http://local/api/a", {"record_id": "REC-200"}),
        make_trace(2, "GET", "http://local/api/b", {"code_ref": "REC-200"}),
        make_trace(3, "GET", "http://local/api/c?record_id=REC-200", {"ok": True}),
    ]
    client = _compile(traces)

    assert "GET /api/c" not in client.operations
    assert any(s.startswith("GET /api/c:") for s in client.skipped)
    assert "GET /api/c" in client.code
    compile(client.code, client.filename, "exec")


def test_generated_readme_lists_operations_and_evidence():
    traces = [
        make_trace(1, "POST", "http://local/api/session", {"session_id": "SESS-8891"}),
        make_trace(2, "GET", "http://local/api/items?sid=SESS-8891", {"items": []}),
    ]
    client = _compile(traces, filename="demo_client.py")
    assert "demo_client.py" in client.readme
    assert "Execution order" in client.readme
    assert "Evidence-backed parameter bindings" in client.readme
    assert "POST /api/session" in client.readme


def test_downloaded_client_matches_generated_code(pipeline):
    """File on disk must match the API response exactly (no CRLF translation)."""
    generated = pipeline["client"]
    resp = pipeline["http"].get(
        "/api/client/download", params={"session": pipeline["session"]}
    )
    assert resp.status_code == 200
    assert resp.text == generated["code"]


def test_full_pipeline_generated_client_replays_successfully(pipeline):
    """The browser-captured workflow compiles and replays with no failures."""
    replay = pipeline["replay"]
    assert replay["status"] == "success"
    assert replay["failed_steps"] == 0
    assert replay["schema_failures"] == 0
    assert replay["total_steps"] >= 6
    assert replay["successful_steps"] == replay["total_steps"]
