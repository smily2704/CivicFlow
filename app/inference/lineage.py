"""Trace lineage helpers: response value extraction and operation templating."""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import unquote, urlsplit

from app.capture.normalizer import flatten_json, leaf_name, plausible_request_value
from app.models.schemas import Trace

SAFE_FIELD_RE = re.compile(r"[^0-9A-Za-z_]")


def _scalar_str(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    return value if isinstance(value, str) else str(value)


def parse_json_body(text: str | None) -> Any | None:
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def response_leaves(trace: Trace) -> list[dict[str, str]]:
    """Identifier-like scalar values of a JSON response with their JSON paths."""
    data = parse_json_body(trace.response_body)
    if data is None:
        return []
    out: list[dict[str, str]] = []
    for path, value in flatten_json(data).items():
        if isinstance(value, (dict, list)) or value is None:
            continue
        s = _scalar_str(value)
        if not plausible_request_value(s):
            continue
        out.append({"path": path, "field": leaf_name(path), "value": s})
    return out


def build_templates(traces: list[Trace]) -> dict[str, str]:
    """Map trace id -> 'METHOD /path/{field}' operation template.

    A path segment is treated as variable only when its exact value was
    already observed in an earlier response (temporal ordering), which keeps
    static segments such as ``search`` or ``latest`` intact.
    """
    known: dict[str, str] = {}
    templates: dict[str, str] = {}
    for t in sorted(traces, key=lambda x: x.seq):
        path = urlsplit(t.url).path
        segments = [unquote(s) for s in path.split("/") if s]
        rendered: list[str] = []
        for seg in segments:
            if seg in known:
                field = SAFE_FIELD_RE.sub("_", known[seg]) or "value"
                rendered.append("{" + field + "}")
            else:
                rendered.append(seg)
        templates[t.id] = f"{t.method} /{'/'.join(rendered)}"
        for leaf in response_leaves(t):
            known.setdefault(leaf["value"], leaf["field"])
    return templates


def operation_of(trace: Trace, templates: dict[str, str]) -> str:
    return templates.get(trace.id, f"{trace.method} {urlsplit(trace.url).path}")
