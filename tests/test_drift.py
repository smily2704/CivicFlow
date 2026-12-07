"""Unit tests for schema drift detection and downstream impact analysis."""
from __future__ import annotations

from app.drift.impact_analysis import analyze_impacts, path_affected
from app.drift.schema_diff import diff_schemas, infer_schema
from app.models.schemas import (
    OperationNode,
    SchemaChange,
    WorkflowEdge,
    WorkflowGraph,
)


def _by_path(changes):
    return {c.path: c for c in changes}


def test_diff_detects_removed_added_type_and_replacement():
    baseline = {"case_id": "CASE-1042", "status": "Pending", "count": 1}
    current = {"case_reference": "CASE-1042", "status": "Pending", "count": 2.5}

    changes, replacements, missing = diff_schemas(baseline, current)
    by_path = _by_path(changes)

    assert by_path["$.case_id"].change == "removed"
    assert by_path["$.case_id"].required is True
    assert by_path["$.case_reference"].change == "added"
    assert by_path["$.count"].change == "type_changed"
    assert "$.case_id" in missing
    assert any(
        r.removed_path == "$.case_id"
        and r.added_path == "$.case_reference"
        and r.same_value
        and r.requires_human_review
        for r in replacements
    )


def test_structure_change_is_detected():
    changes, _, missing = diff_schemas(
        {"parties": {"petitioner": "A"}},
        {"parties": "unknown"},
    )
    by_path = _by_path(changes)
    assert by_path["$.parties"].change == "structure_changed"
    assert by_path["$.parties"].required is True
    assert by_path["$.parties.petitioner"].change == "removed"
    assert by_path["$.parties.petitioner"].required is False
    assert missing == []


def test_infer_schema_collapses_list_elements():
    schema = infer_schema({"results": [{"case_id": "A"}, {"case_id": "B"}], "count": 2})
    assert schema["$.results"] == "list"
    assert schema["$.results[*].case_id"] == "str"
    assert schema["$.count"] == "int"


def test_path_affected_matches_exact_and_descendants_only():
    assert path_affected("$.case_id", "$.case_id")
    assert path_affected("$.parties.petitioner", "$.parties")
    assert path_affected("$.items[0].id", "$.items[0].id")
    assert not path_affected("$.status", "$.case_id")
    assert not path_affected("$.case_ids", "$.case_id")


def _graph_with_edge(source: str, dest: str) -> WorkflowGraph:
    return WorkflowGraph(
        session="test",
        nodes=[
            OperationNode(id=source, method="GET", template="/a"),
            OperationNode(id=dest, method="GET", template="/b"),
        ],
        edges=[
            WorkflowEdge(
                source=source,
                dest=dest,
                source_path="$.case_id",
                source_field="case_id",
                dest_param="case_id",
                dest_location="path",
                confidence="OBSERVED",
            )
        ],
        order=[source, dest],
        valid=True,
    )


def test_removed_consumed_field_is_high_severity_and_breaks():
    change = SchemaChange(path="$.case_id", change="removed", baseline_type="str", required=True)
    deps = [{"source_path": "$.case_id", "dest_operation": "GET /a"}]
    impacts = analyze_impacts([change], _graph_with_edge("GET /a", "GET /b"), deps, [])

    assert len(impacts) == 1
    impact = impacts[0]
    assert impact.severity == "HIGH"
    assert impact.breaks is True
    assert "GET /a" in impact.operation
    assert "GET /b" in impact.downstream


def test_unconsumed_field_is_low_severity_and_does_not_break():
    change = SchemaChange(path="$.unused", change="added", current_type="str")
    impacts = analyze_impacts([change], None, [], [])
    assert impacts == []

    change = SchemaChange(path="$.unused", change="removed", baseline_type="str")
    impacts = analyze_impacts([change], None, [], [])
    assert len(impacts) == 1
    assert impacts[0].severity == "LOW"
    assert impacts[0].breaks is False
