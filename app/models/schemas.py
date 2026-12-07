"""Pydantic models shared across CIVICFLOW."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Confidence = Literal["OBSERVED", "INFERRED", "AMBIGUOUS", "UNCONFIRMED"]


# --------------------------------------------------------------------------- #
# Capture
# --------------------------------------------------------------------------- #
class Trace(BaseModel):
    id: str
    session: str
    seq: int
    method: str
    url: str
    path: str
    query: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    request_body: str | None = None
    request_content_type: str | None = None
    status: int | None = None
    response_content_type: str | None = None
    response_body: str | None = None
    started_at: float = 0.0
    finished_at: float = 0.0
    duration_ms: float = 0.0
    resource_type: str = ""


class DiscoverRequest(BaseModel):
    base_url: str | None = None
    headless: bool = True
    portal_path: str = "/demo/portal.html?autorun=1"
    wait_timeout_ms: int = 30000


# --------------------------------------------------------------------------- #
# Inference
# --------------------------------------------------------------------------- #
class DestItem(BaseModel):
    location: Literal["path", "query", "body"]
    key: str
    json_path: str
    value: str


class DependencyInstance(BaseModel):
    id: str
    session: str
    source_trace_id: str
    source_operation: str
    source_path: str
    source_field: str
    value: str
    dest_trace_id: str
    dest_operation: str
    dest_location: str
    dest_key: str
    dest_param: str
    confidence: Confidence
    evidence_trace_ids: list[str] = Field(default_factory=list)
    note: str = ""


class OperationNode(BaseModel):
    id: str
    method: str
    template: str
    trace_count: int = 0
    sample_trace_id: str | None = None
    first_seq: int = 10**9


class WorkflowEdge(BaseModel):
    source: str
    dest: str
    source_path: str
    source_field: str
    dest_param: str
    dest_location: str
    confidence: Confidence
    evidence: list[str] = Field(default_factory=list)
    note: str = ""


class WorkflowGraph(BaseModel):
    session: str
    nodes: list[OperationNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)
    order: list[str] = Field(default_factory=list)
    cycles: list[list[str]] = Field(default_factory=list)
    valid: bool = True
    rejected: list[dict[str, Any]] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Drift
# --------------------------------------------------------------------------- #
class SchemaChange(BaseModel):
    path: str
    change: Literal["added", "removed", "type_changed", "structure_changed"]
    baseline_type: str | None = None
    current_type: str | None = None
    required: bool = False
    detail: str = ""


class ReplacementCandidate(BaseModel):
    removed_path: str
    added_path: str
    same_value: bool = True
    requires_human_review: bool = True
    note: str = ""


class ImpactItem(BaseModel):
    operation: str
    affected_field: str
    change: str
    severity: Literal["HIGH", "MEDIUM", "LOW"]
    breaks: bool
    downstream: list[str] = Field(default_factory=list)
    detail: str = ""


class DriftReport(BaseModel):
    id: str
    created_at: float
    operation: str | None = None
    changes: list[SchemaChange] = Field(default_factory=list)
    replacements: list[ReplacementCandidate] = Field(default_factory=list)
    missing_required: list[str] = Field(default_factory=list)
    impacts: list[ImpactItem] = Field(default_factory=list)
    summary: str = ""
    requires_human_review: bool = False


class AnalyzeDriftRequest(BaseModel):
    baseline: dict[str, Any] | None = None
    current: dict[str, Any] | None = None
    trace_id: str | None = None
    operation: str | None = None


# --------------------------------------------------------------------------- #
# Replay
# --------------------------------------------------------------------------- #
class ReplayStep(BaseModel):
    step: int
    operation: str
    ok: bool
    http_status: int | None = None
    latency_ms: float | None = None
    extracted: dict[str, str] = Field(default_factory=dict)
    schema_ok: bool | None = None
    error: str | None = None


class ReplayReport(BaseModel):
    id: str
    created_at: float
    client: str
    base_url: str
    status: Literal["success", "partial", "failed"]
    total_steps: int = 0
    successful_steps: int = 0
    failed_steps: int = 0
    schema_failures: int = 0
    extraction_failures: int = 0
    total_latency_ms: float = 0.0
    steps: list[ReplayStep] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class ReplayRequest(BaseModel):
    session: str | None = None
    base_url: str | None = None
    client_path: str | None = None


# --------------------------------------------------------------------------- #
# Compiler
# --------------------------------------------------------------------------- #
class GenerateClientRequest(BaseModel):
    session: str | None = None
    filename: str = "court_case_client.py"


class GeneratedClient(BaseModel):
    filename: str
    path: str
    code: str
    readme: str
    operations: list[str] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)
    bindings: list[dict[str, Any]] = Field(default_factory=list)
