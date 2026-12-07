"""CIVICFLOW REST API."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app import config, database
from app.capture.browser import capture_portal
from app.compiler.httpx_generator import generate_client
from app.drift.impact_analysis import analyze_impacts
from app.drift.schema_diff import build_drift_report
from app.inference.dependency import infer_dependencies, operation_dependencies
from app.inference.lineage import build_templates
from app.inference.workflow_graph import build_graph
from app.models.schemas import (
    AnalyzeDriftRequest,
    DependencyInstance,
    DiscoverRequest,
    GenerateClientRequest,
    ReplayRequest,
    Trace,
    WorkflowGraph,
)
from app.replay.validator import run_client

router = APIRouter(prefix="/api")


def _pipeline(session: str | None) -> tuple[str, list[Trace], dict[str, str], list[DependencyInstance], WorkflowGraph]:
    session = session or database.latest_session()
    if not session:
        raise HTTPException(status_code=404, detail="no captured session yet - run POST /api/discover first")
    rows = database.get_traces(session)
    if not rows:
        raise HTTPException(status_code=404, detail=f"no traces for session {session}")
    traces = [Trace(**r) for r in rows]
    templates = build_templates(traces)
    dep_rows = database.get_dependencies(session)
    deps = [DependencyInstance(**d) for d in dep_rows]
    if not deps:
        deps = infer_dependencies(traces, templates)
        database.save_dependencies(session, deps)
    graph_row = database.get_graph(session)
    graph = WorkflowGraph(**graph_row) if graph_row else build_graph(session, traces, deps, templates)
    if not graph_row:
        database.save_graph(graph)
    return session, traces, templates, deps, graph


def _benchmark_module() -> Any:
    root = str(config.ROOT_DIR)
    if root not in sys.path:
        sys.path.insert(0, root)
    from evaluation import benchmark  # type: ignore

    return benchmark


# --------------------------------------------------------------------------- #
@router.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "database": str(config.db_path()),
    }


@router.post("/discover")
async def discover(req: DiscoverRequest) -> dict[str, Any]:
    """Drive the demo portal in Chromium and capture the resulting API traffic."""
    base_url = (req.base_url or config.default_base_url()).rstrip("/")
    if not config.is_loopback_url(base_url):
        raise HTTPException(status_code=400, detail="discovery is restricted to loopback origins")

    session = "sess_" + database.new_id()
    try:
        traces = await capture_portal(
            base_url=base_url,
            portal_path=req.portal_path,
            headless=req.headless,
            wait_timeout_ms=req.wait_timeout_ms,
            session=session,
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"browser capture failed: {exc}") from exc

    if not traces:
        raise HTTPException(
            status_code=502,
            detail="no API traffic captured - is the server running on " + base_url + "?",
        )

    database.save_traces(session, traces)
    templates = build_templates(traces)
    deps = infer_dependencies(traces, templates)
    database.save_dependencies(session, deps)
    graph = build_graph(session, traces, deps, templates)
    database.save_graph(graph)

    confirmed = [d for d in deps if d.confidence in ("OBSERVED", "INFERRED")]
    return {
        "session": session,
        "trace_count": len(traces),
        "endpoint_count": len(graph.nodes),
        "dependency_instances": len(deps),
        "confirmed_dependencies": len(confirmed),
        "ambiguous": sum(1 for d in deps if d.confidence == "AMBIGUOUS"),
        "unconfirmed": sum(1 for d in deps if d.confidence == "UNCONFIRMED"),
        "graph_valid": graph.valid,
        "order": graph.order,
        "operations": [n.id for n in graph.nodes],
    }


@router.get("/traces")
def traces(session: str | None = None) -> dict[str, Any]:
    session = session or database.latest_session()
    if not session:
        return {"session": None, "traces": []}
    rows = database.get_traces(session)
    return {"session": session, "count": len(rows), "traces": rows}


@router.get("/endpoints")
def endpoints(session: str | None = None) -> dict[str, Any]:
    session_id, traces_, templates, _, graph = _pipeline(session)
    grouped: dict[str, dict[str, Any]] = {}
    for t in traces_:
        op = templates.get(t.id, f"{t.method} {t.path}")
        g = grouped.setdefault(
            op,
            {
                "operation": op,
                "method": t.method,
                "count": 0,
                "status": t.status,
                "sample_path": t.path,
                "sample_query": t.query,
                "response_content_type": t.response_content_type,
                "first_seq": t.seq,
            },
        )
        g["count"] += 1
    return {
        "session": session_id,
        "count": len(grouped),
        "endpoints": sorted(grouped.values(), key=lambda g: g["first_seq"]),
        "graph_order": graph.order,
    }


@router.get("/dependencies")
def dependencies(session: str | None = None) -> dict[str, Any]:
    session_id, _, _, deps, _ = _pipeline(session)
    return {
        "session": session_id,
        "count": len(deps),
        "instances": [d.model_dump() for d in deps],
        "operations": operation_dependencies(deps),
    }


@router.get("/workflow")
def workflow(session: str | None = None) -> dict[str, Any]:
    _, _, _, _, graph = _pipeline(session)
    return graph.model_dump()


@router.post("/generate-client")
def generate(req: GenerateClientRequest) -> dict[str, Any]:
    session_id, traces_, _, deps, graph = _pipeline(req.session)
    filename = Path(req.filename).name
    if not filename.endswith(".py"):
        raise HTTPException(status_code=400, detail="filename must end with .py")
    client = generate_client(traces_, graph, deps, session_id, filename=filename)
    out_path = config.generated_dir() / filename
    # Force LF so the on-disk artifact matches the API response byte-for-byte
    # across platforms (Path.write_text otherwise translates to CRLF on Windows).
    out_path.write_text(client.code, encoding="utf-8", newline="\n")
    (config.generated_dir() / (Path(filename).stem + "_README.md")).write_text(
        client.readme, encoding="utf-8", newline="\n"
    )
    client.path = str(out_path)
    database.save_client(session_id, client)
    return client.model_dump()


@router.get("/client")
def get_client(session: str | None = None) -> dict[str, Any]:
    client = database.get_client(session)
    if client is None:
        session_id, traces_, _, deps, graph = _pipeline(session)
        generated = generate_client(traces_, graph, deps, session_id)
        client = generated.model_dump()
    return client


@router.get("/client/download")
def download_client(session: str | None = None) -> FileResponse:
    client = database.get_client(session)
    if client is None:
        raise HTTPException(status_code=404, detail="no generated client yet - POST /api/generate-client")
    path = Path(client["path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"generated file missing: {path}")
    return FileResponse(str(path), filename=path.name, media_type="text/x-python")


@router.post("/analyze-drift")
def analyze_drift(req: AnalyzeDriftRequest) -> dict[str, Any]:
    baseline = req.baseline
    operation = req.operation
    if baseline is None:
        if not req.trace_id:
            raise HTTPException(status_code=400, detail="provide 'baseline' JSON or a 'trace_id'")
        row = next((r for r in database.get_traces(None) if r["id"] == req.trace_id), None)
        if row is None:
            raise HTTPException(status_code=404, detail=f"trace {req.trace_id} not found")
        try:
            baseline = json.loads(row["response_body"] or "null")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="baseline trace has no JSON response") from exc
        operation = operation or f"{row['method']} {row['path']}"
    if req.current is None:
        raise HTTPException(status_code=400, detail="'current' response JSON is required")

    try:
        session_id, _, _, deps, graph = _pipeline(None)
    except HTTPException:
        session_id, deps, graph = None, [], None

    changes_report = build_drift_report(baseline, req.current, operation=operation)
    impacts = analyze_impacts(changes_report.changes, graph, deps, changes_report.replacements)
    changes_report.impacts = impacts
    if impacts or changes_report.missing_required:
        changes_report.requires_human_review = True
    if impacts:
        changes_report.summary += f" {len(impacts)} downstream operation(s) affected."
    database.save_drift(changes_report)
    return changes_report.model_dump()


@router.post("/replay")
def replay(req: ReplayRequest) -> dict[str, Any]:
    base_url = (req.base_url or config.default_base_url()).rstrip("/")
    if not config.is_loopback_url(base_url):
        raise HTTPException(status_code=400, detail="replay is restricted to loopback origins")

    client_path = req.client_path
    session_id = req.session or database.latest_session()
    if client_path is None:
        client = database.get_client(session_id)
        if client is None:
            raise HTTPException(status_code=400, detail="no generated client - POST /api/generate-client first")
        client_path = client["path"]
    if not Path(client_path).exists():
        raise HTTPException(status_code=404, detail=f"generated client missing: {client_path}")

    report = run_client(str(client_path), base_url)
    database.save_replay(report, session_id)
    return report.model_dump()


@router.get("/metrics")
def metrics() -> dict[str, Any]:
    bench = _benchmark_module()
    result = bench.evaluate()
    replays = database.get_replays(20)
    if replays:
        successes = sum(1 for r in replays if r.get("status") == "success")
        result["replay"] = {
            "runs": len(replays),
            "successful": successes,
            "success_rate": round(successes / len(replays), 3),
            "latest": replays[0],
        }
    else:
        result["replay"] = {
            "runs": 0,
            "successful": 0,
            "success_rate": None,
            "note": "no replay executed yet - run POST /api/replay",
        }
    return result


@router.get("/reports")
def reports() -> dict[str, Any]:
    return {
        "drift": database.get_drifts(10),
        "replays": database.get_replays(10),
        "latest_replay": database.latest_replay(),
        "sessions": sorted({t["session"] for t in database.get_traces(None)}),
    }
