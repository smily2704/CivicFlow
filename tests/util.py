"""Helpers for building synthetic traces in unit tests."""
from __future__ import annotations

import json
from urllib.parse import parse_qsl, urlsplit

from app.models.schemas import Trace


def make_trace(
    seq: int,
    method: str,
    url: str,
    response: object | None = None,
    body: object | None = None,
    status: int = 200,
    session: str = "test",
    response_content_type: str | None = "application/json",
    raw_response: str | None = None,
) -> Trace:
    parts = urlsplit(url)
    if raw_response is not None:
        text = raw_response
        ctype = response_content_type or "text/html"
    elif response is not None:
        text = json.dumps(response)
        ctype = response_content_type or "application/json"
    else:
        text = None
        ctype = None
    return Trace(
        id=f"tt{seq}",
        session=session,
        seq=seq,
        method=method.upper(),
        url=url,
        path=parts.path,
        query=dict(parse_qsl(parts.query, keep_blank_values=True)),
        request_body=json.dumps(body) if body is not None else None,
        request_content_type="application/json" if body is not None else None,
        status=status,
        response_content_type=ctype,
        response_body=text,
        started_at=float(seq),
        finished_at=float(seq) + 0.01,
        duration_ms=10.0,
    )


def run_inference(traces: list[Trace]):
    from app.inference.dependency import infer_dependencies
    from app.inference.lineage import build_templates

    templates = build_templates(traces)
    deps = infer_dependencies(traces, templates)
    return templates, deps
