"""Deterministic benchmark with known ground-truth dependencies.

Every scenario is a synthetic micro-workflow. Ground truth is declared as
``(source_seq, dest_seq, dest_param)`` and resolved to operation ids through
the same templating engine used in production, so the comparison is exact.

The baseline is simple exact JSON-leaf value matching: first preceding
response wins, no plausibility filtering, no ambiguity detection and no
cycle/self-dependency rejection - i.e. matching without provenance validation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from app.drift.schema_diff import build_drift_report, diff_schemas, infer_schema
from app.inference.dependency import dest_items, infer_dependencies
from app.inference.lineage import build_templates, flatten_json, parse_json_body, response_leaves
from app.inference.workflow_graph import build_graph
from app.models.schemas import Trace
from evaluation.metrics import precision_recall_f1, reconstruction_accuracy


@dataclass
class Scenario:
    name: str
    description: str
    traces: list[Trace] = field(default_factory=list)
    ground_truth: list[tuple[int, int, str]] = field(default_factory=list)


def _trace(seq: int, method: str, url: str, response: Any = None, body: Any = None) -> Trace:
    parts = urlsplit(url)
    return Trace(
        id=f"bt{seq}",
        session="benchmark",
        seq=seq,
        method=method,
        url=url,
        path=parts.path,
        query=dict(parse_qsl(parts.query, keep_blank_values=True)),
        request_body=json.dumps(body) if body is not None else None,
        request_content_type="application/json" if body is not None else None,
        status=200,
        response_content_type="application/json" if response is not None else None,
        response_body=json.dumps(response) if response is not None else None,
        started_at=float(seq),
        finished_at=float(seq) + 0.01,
        duration_ms=10.0,
    )


def build_scenarios() -> dict[str, Scenario]:
    s: dict[str, Scenario] = {}

    s["simple_sequential"] = Scenario(
        name="simple_sequential",
        description="Search response id used as a path parameter by two later calls.",
        traces=[
            _trace(1, "GET", "http://local/api/cases/search?q=WP-1",
                   {"results": [{"case_id": "CASE-77", "q": "WP-1"}]}),
            _trace(2, "GET", "http://local/api/cases/CASE-77",
                   {"case_id": "CASE-77", "status": "Open"}),
            _trace(3, "GET", "http://local/api/cases/CASE-77/events",
                   {"case_id": "CASE-77", "events": []}),
        ],
        ground_truth=[(1, 2, "case_id"), (2, 3, "case_id")],
    )

    s["nested_json"] = Scenario(
        name="nested_json",
        description="Value nested three levels deep in a JSON response used as a query parameter.",
        traces=[
            _trace(1, "GET", "http://local/api/bootstrap",
                   {"data": {"session": {"session_key": "KEY-77"}}}),
            _trace(2, "GET", "http://local/api/things?session_key=KEY-77",
                   {"things": [{"thing_id": "TH-1"}]}),
        ],
        ground_truth=[(1, 2, "session_key")],
    )

    s["multiple_candidates_same_field"] = Scenario(
        name="multiple_candidates_same_field",
        description="Same value echoed by two responses under the same field name (propagation).",
        traces=[
            _trace(1, "GET", "http://local/api/a", {"record_id": "REC-100"}),
            _trace(2, "GET", "http://local/api/b", {"record_id": "REC-100"}),
            _trace(3, "GET", "http://local/api/c?record_id=REC-100", {"ok": True}),
        ],
        ground_truth=[(2, 3, "record_id")],
    )

    s["ambiguous_sources"] = Scenario(
        name="ambiguous_sources",
        description="Same value published by two different fields: provenance is ambiguous.",
        traces=[
            _trace(1, "GET", "http://local/api/a", {"record_id": "REC-200"}),
            _trace(2, "GET", "http://local/api/b", {"code_ref": "REC-200"}),
            _trace(3, "GET", "http://local/api/c?record_id=REC-200", {"ok": True}),
        ],
        ground_truth=[],  # must NOT be confirmed as a dependency
    )

    s["query_parameter"] = Scenario(
        name="query_parameter",
        description="Token from a POST response used as a query parameter.",
        traces=[
            _trace(1, "POST", "http://local/api/auth", {"auth_token": "TOK-55", "expires_in": 3600}),
            _trace(2, "GET", "http://local/api/reports?auth_token=TOK-55", {"reports": []}),
        ],
        ground_truth=[(1, 2, "auth_token")],
    )

    s["post_payload"] = Scenario(
        name="post_payload",
        description="Identifier extracted from a response embedded in a later POST payload.",
        traces=[
            _trace(1, "GET", "http://local/api/forms/prepare", {"form_id": "FORM-9"}),
            _trace(2, "POST", "http://local/api/forms/submit",
                   {"submitted": True}, body={"form_id": "FORM-9", "value": "42"}),
        ],
        ground_truth=[(1, 2, "form_id")],
    )

    s["missing_source_field"] = Scenario(
        name="missing_source_field",
        description="Request parameter whose value never appeared in any earlier response.",
        traces=[
            _trace(1, "GET", "http://local/api/one", {"alpha_id": "ALPHA-1"}),
            _trace(2, "GET", "http://local/api/two?beta_id=BETA-9", {"ok": True}),
        ],
        ground_truth=[],
    )

    s["low_information_value"] = Scenario(
        name="low_information_value",
        description="Static status filter must not be inferred as a dependency.",
        traces=[
            _trace(1, "GET", "http://local/api/cases",
                   {"status": "Pending", "cases": [{"case_ref": "C-1"}]}),
            _trace(2, "GET", "http://local/api/cases?status=Pending", {"cases": []}),
        ],
        ground_truth=[],
    )

    s["self_dependency"] = Scenario(
        name="self_dependency",
        description="Repeated operation consuming its own earlier response (self edge must be rejected).",
        traces=[
            _trace(1, "GET", "http://local/api/pages", {"page_token": "PG-1"}),
            _trace(2, "GET", "http://local/api/pages?page_token=PG-1", {"pages": []}),
        ],
        ground_truth=[],
    )

    return s


# --------------------------------------------------------------------------- #
def naive_baseline(traces: list[Trace], templates: dict[str, str]) -> set[tuple[str, str, str]]:
    """Exact JSON-leaf value matching without provenance validation."""
    ordered = sorted(traces, key=lambda t: t.seq)
    leaves = [response_leaves_all(t) for t in ordered]
    edges: set[tuple[str, str, str]] = set()
    for i, dest in enumerate(ordered):
        for item in dest_items(dest):
            for j in range(i):
                match = next((lf for lf in leaves[j] if lf["value"] == item.value), None)
                if match is None:
                    continue
                param = match["field"] if item.location == "path" else item.key
                edges.add((templates[ordered[j].id], templates[dest.id], param))
                break  # first preceding source wins, no ambiguity handling
    return edges


def response_leaves_all(trace: Trace) -> list[dict[str, str]]:
    """Like lineage.response_leaves but without plausibility filtering."""
    from app.capture.normalizer import flatten_json as _flatten
    from app.inference.lineage import leaf_name as _leaf

    data = parse_json_body(trace.response_body)
    if data is None:
        return []
    out = []
    for path, value in _flatten(data).items():
        if isinstance(value, (dict, list)) or value is None:
            continue
        s = "true" if value is True else "false" if value is False else (
            value if isinstance(value, str) else str(value)
        )
        out.append({"path": path, "field": _leaf(path), "value": s})
    return out


# --------------------------------------------------------------------------- #
def evaluate() -> dict[str, Any]:
    scenarios = build_scenarios()
    per_scenario: dict[str, Any] = {}
    gt_all: set[tuple[str, str, str]] = set()
    pred_all: set[tuple[str, str, str]] = set()
    base_all: set[tuple[str, str, str]] = set()
    exact_flags: list[bool] = []
    cycles_detected = 0

    for name, sc in scenarios.items():
        templates = build_templates(sc.traces)
        by_seq = {t.seq: t for t in sc.traces}
        gt = {
            (templates[by_seq[s].id], templates[by_seq[d].id], p)
            for s, d, p in sc.ground_truth
        }
        deps = infer_dependencies(sc.traces, templates)
        graph = build_graph("benchmark", sc.traces, deps, templates)
        pred = {(e.source, e.dest, e.dest_param) for e in graph.edges}
        base = naive_baseline(sc.traces, templates)

        ours = precision_recall_f1(pred, gt)
        baseline = precision_recall_f1(base, gt)
        exact = pred == gt and graph.valid
        exact_flags.append(exact)
        if graph.cycles:
            cycles_detected += len(graph.cycles)

        per_scenario[name] = {
            "description": sc.description,
            "ground_truth": sorted(f"{a} -> {b} [{c}]" for a, b, c in gt),
            "predicted": sorted(f"{a} -> {b} [{c}]" for a, b, c in pred),
            "rejected": graph.rejected,
            "civicflow": ours,
            "baseline": baseline,
            "exact_match": exact,
        }
        gt_all |= gt
        pred_all |= pred
        base_all |= base

    # ---- schema drift scenario (actual computed result) ------------------- #
    baseline_response = {"case_id": "CASE-1042", "status": "Pending"}
    changed_response = {"case_reference": "CASE-1042", "status": "Pending"}
    drift_changes, drift_replacements, drift_missing = diff_schemas(
        baseline_response, changed_response
    )
    drift_report = build_drift_report(baseline_response, changed_response, operation="GET /api/cases/{case_id}")
    drift_result = {
        "baseline_schema": infer_schema(baseline_response),
        "current_schema": infer_schema(changed_response),
        "changes": [c.model_dump() for c in drift_changes],
        "missing_required": drift_missing,
        "replacement_candidates": [r.model_dump() for r in drift_replacements],
        "detected_removed_case_id": any(
            c.path == "$.case_id" and c.change == "removed" for c in drift_changes
        ),
        "detected_added_case_reference": any(
            c.path == "$.case_reference" and c.change == "added" for c in drift_changes
        ),
        "flagged_for_human_review": drift_report.requires_human_review,
    }

    return {
        "benchmark": {
            "scenarios": len(scenarios),
            "ground_truth_dependencies": len(gt_all),
            "method": "deterministic synthetic workflows with declared ground truth",
        },
        "civicflow": {
            **precision_recall_f1(pred_all, gt_all),
            "workflow_reconstruction_accuracy": reconstruction_accuracy(exact_flags),
        },
        "baseline_exact_value_matching": precision_recall_f1(base_all, gt_all),
        "per_scenario": per_scenario,
        "schema_drift_scenario": drift_result,
        "cycles_detected": cycles_detected,
        "limitations": [
            "Synthetic workflows only; no real-world API corpus has been evaluated.",
            "The baseline is a single simple matcher, not the state of the art.",
            "Metrics describe this benchmark, not generalisation performance.",
        ],
    }
