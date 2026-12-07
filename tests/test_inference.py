"""Unit tests for templating, dependency inference and graph construction."""
from __future__ import annotations

from app.inference.dependency import infer_dependencies
from app.inference.lineage import build_templates
from app.inference.workflow_graph import build_graph
from tests.util import make_trace


def _infer(traces):
    templates = build_templates(traces)
    deps = infer_dependencies(traces, templates)
    graph = build_graph("test", traces, deps, templates)
    return templates, deps, graph


def test_operation_templating_uses_temporally_prior_values():
    traces = [
        make_trace(1, "GET", "http://local/api/cases/search?q=WP-1",
                   {"results": [{"case_id": "CASE-77"}]}),
        make_trace(2, "GET", "http://local/api/cases/CASE-77", {"case_id": "CASE-77"}),
        make_trace(3, "GET", "http://local/api/cases/CASE-77/history",
                   {"case_id": "CASE-77"}),
    ]
    templates = build_templates(traces)
    assert templates["tt1"] == "GET /api/cases/search"
    assert templates["tt2"] == "GET /api/cases/{case_id}"
    assert templates["tt3"] == "GET /api/cases/{case_id}/history"


def test_observed_path_dependency_records_source_evidence():
    traces = [
        make_trace(1, "GET", "http://local/api/cases/search?q=WP-1",
                   {"results": [{"case_id": "CASE-77"}]}),
        make_trace(2, "GET", "http://local/api/cases/CASE-77", {"case_id": "CASE-77"}),
    ]
    _, deps, _ = _infer(traces)
    matches = [
        d for d in deps
        if d.dest_trace_id == "tt2" and d.dest_location == "path" and d.value == "CASE-77"
    ]
    assert len(matches) == 1
    dep = matches[0]
    assert dep.confidence == "OBSERVED"
    assert dep.source_operation == "GET /api/cases/search"
    assert dep.source_path == "$.results[0].case_id"
    assert dep.source_field == "case_id"
    assert dep.evidence_trace_ids == ["tt1", "tt2"]


def test_competing_source_fields_are_ambiguous_and_not_graphed():
    traces = [
        make_trace(1, "GET", "http://local/api/a", {"record_id": "REC-200"}),
        make_trace(2, "GET", "http://local/api/b", {"code_ref": "REC-200"}),
        make_trace(3, "GET", "http://local/api/c?record_id=REC-200", {"ok": True}),
    ]
    _, deps, graph = _infer(traces)
    matches = [
        d for d in deps
        if d.dest_trace_id == "tt3" and d.dest_location == "query" and d.dest_param == "record_id"
    ]
    assert len(matches) == 1
    assert matches[0].confidence == "AMBIGUOUS"
    assert graph.edges == []
    assert any(r["confidence"] == "AMBIGUOUS" for r in graph.rejected)


def test_low_information_values_do_not_create_dependencies():
    traces = [
        make_trace(1, "GET", "http://local/api/cases",
                   {"status": "Pending", "cases": [{"case_ref": "C-1"}]}),
        make_trace(2, "GET", "http://local/api/cases?status=Pending", {"cases": []}),
    ]
    _, deps, graph = _infer(traces)
    assert deps == []
    assert graph.edges == []


def test_self_dependency_is_rejected():
    traces = [
        make_trace(1, "GET", "http://local/api/pages", {"page_token": "PG-1"}),
        make_trace(2, "GET", "http://local/api/pages?page_token=PG-1", {"pages": []}),
    ]
    templates, deps, graph = _infer(traces)
    assert templates["tt2"] == "GET /api/pages"
    assert any(d.dest_param == "page_token" for d in deps)
    assert graph.edges == []
    assert any("self" in r["reason"] for r in graph.rejected)


def test_body_binding_uses_json_path():
    traces = [
        make_trace(1, "GET", "http://local/api/forms/prepare", {"form_id": "FORM-9"}),
        make_trace(2, "POST", "http://local/api/forms/submit", {"submitted": True},
                   body={"form_id": "FORM-9", "value": "42"}),
    ]
    _, deps, _ = _infer(traces)
    body_deps = [
        d for d in deps if d.dest_trace_id == "tt2" and d.dest_location == "body"
    ]
    assert any(
        d.dest_param == "form_id"
        and d.dest_key == "$.form_id"
        and d.confidence == "OBSERVED"
        for d in body_deps
    )


def test_raw_text_match_is_unconfirmed_not_confirmed():
    traces = [
        make_trace(1, "GET", "http://local/api/raw",
                   raw_response="identifier ZZZ-9 present here",
                   response_content_type="text/plain"),
        make_trace(2, "GET", "http://local/api/next?ref=ZZZ-9", {"ok": True}),
    ]
    _, deps, graph = _infer(traces)
    unconfirmed = [d for d in deps if d.confidence == "UNCONFIRMED"]
    assert unconfirmed
    assert unconfirmed[0].dest_param == "ref"
    assert graph.edges == []
