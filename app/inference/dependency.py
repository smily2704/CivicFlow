"""Evidence-backed dependency inference (core algorithm).

For every value used by a later request (path segment, query parameter or JSON
payload field) the engine searches strictly earlier JSON responses for an exact
value match and records the source JSON path plus trace identifiers as evidence.

Confidence categories (honest, no invented scores):
  OBSERVED    - exact JSON leaf match from a single lineage field.
  INFERRED    - embedded/substring match, or the source JSON path is not unique
                inside the source response: plausible, needs validation.
  AMBIGUOUS   - several preceding responses carry the value under *different*
                field names: competing provenance, never auto-repaired.
  UNCONFIRMED - the value only appears in raw response text without a JSON path.
"""
from __future__ import annotations

import uuid
from urllib.parse import parse_qsl, unquote, urlsplit

from app.capture.normalizer import flatten_json, leaf_name, plausible_request_value
from app.inference.lineage import parse_json_body, response_leaves
from app.models.schemas import DependencyInstance, DestItem, Trace


def dest_items(trace: Trace) -> list[DestItem]:
    """Values that the browser actually sent: path, query and JSON payload."""
    parts = urlsplit(trace.url)
    items: list[DestItem] = []
    for i, seg in enumerate(s for s in parts.path.split("/") if s):
        items.append(DestItem(location="path", key=str(i), json_path=f"$.path[{i}]", value=unquote(seg)))
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        items.append(DestItem(location="query", key=key, json_path=f"$.query.{key}", value=value))
    body = parse_json_body(trace.request_body)
    if isinstance(body, (dict, list)):
        for path, value in flatten_json(body).items():
            if isinstance(value, (dict, list)) or value is None:
                continue
            items.append(
                DestItem(location="body", key=leaf_name(path), json_path=path, value=_as_str(value))
            )
    return items


def _as_str(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else str(value)


def _confidence_rank(c: str) -> int:
    return {"OBSERVED": 3, "INFERRED": 2, "AMBIGUOUS": 1, "UNCONFIRMED": 0}.get(c, 0)


def infer_dependencies(traces: list[Trace], templates: dict[str, str]) -> list[DependencyInstance]:
    ordered = sorted(traces, key=lambda t: t.seq)
    leaves = [response_leaves(t) for t in ordered]
    raw_texts = [t.response_body or "" for t in ordered]
    deps: list[DependencyInstance] = []

    for i, dest in enumerate(ordered):
        dest_op = templates.get(dest.id, f"{dest.method} {dest.path}")
        if (dest.status or 0) >= 400:
            continue
        for item in dest_items(dest):
            if not plausible_request_value(item.value):
                continue

            exact: list[tuple[int, dict[str, str]]] = []
            embedded: list[tuple[int, dict[str, str]]] = []
            for j in range(i):
                if (ordered[j].status or 0) >= 400:
                    continue
                for leaf in leaves[j]:
                    if leaf["value"] == item.value:
                        exact.append((j, leaf))
                    elif len(leaf["value"]) >= 6 and leaf["value"] in item.value:
                        embedded.append((j, leaf))

            candidates = exact or embedded
            is_exact = bool(exact)

            if not candidates:
                # Raw text fallback: value visible but without JSON path evidence.
                for j in range(i):
                    if item.value and item.value in raw_texts[j]:
                        deps.append(
                            _make(
                                session=dest.session,
                                source=ordered[j],
                                source_path="",
                                source_field="",
                                dest=dest,
                                item=item,
                                templates=templates,
                                confidence="UNCONFIRMED",
                                evidence=[ordered[j].id, dest.id],
                                note="value found only in raw response text; no JSON path evidence",
                            )
                        )
                        break
                continue

            # Nearest preceding producer first.
            candidates.sort(key=lambda c: c[0], reverse=True)
            fields = sorted({leaf["field"] for _, leaf in candidates})
            all_evidence = [ordered[j].id for j, _ in candidates] + [dest.id]
            nearest_j, nearest_leaf = candidates[0]

            if len(fields) > 1:
                confidence = "AMBIGUOUS"
                note = "competing source fields for the same value: " + ", ".join(fields)
            elif not is_exact:
                confidence = "INFERRED"
                note = "embedded (substring) match inside a larger request value"
            elif len(candidates) > 1 and _path_count(candidates[0], candidates) > 1:
                confidence = "INFERRED"
                note = "value appears at multiple JSON paths in the source response"
            else:
                confidence = "OBSERVED"
                note = (
                    "single preceding producer"
                    if len(candidates) == 1
                    else f"value propagated through {len(candidates)} responses; nearest producer selected"
                )

            deps.append(
                _make(
                    session=dest.session,
                    source=ordered[nearest_j],
                    source_path=nearest_leaf["path"],
                    source_field=nearest_leaf["field"],
                    dest=dest,
                    item=item,
                    templates=templates,
                    confidence=confidence,
                    evidence=all_evidence,
                    note=note,
                )
            )
    return deps


def _path_count(nearest: tuple[int, dict[str, str]], candidates: list[tuple[int, dict[str, str]]]) -> int:
    return len({leaf["path"] for j, leaf in candidates if j == nearest[0]})


def _make(
    *,
    session: str,
    source: Trace,
    source_path: str,
    source_field: str,
    dest: Trace,
    item: DestItem,
    templates: dict[str, str],
    confidence: str,
    evidence: list[str],
    note: str,
) -> DependencyInstance:
    if item.location == "path":
        dest_key = item.value
        dest_param = source_field or "value"
    else:
        dest_key = item.key if item.location == "query" else item.json_path
        dest_param = item.key
    return DependencyInstance(
        id="dep_" + uuid.uuid4().hex[:12],
        session=session,
        source_trace_id=source.id,
        source_operation=templates.get(source.id, f"{source.method} {source.path}"),
        source_path=source_path,
        source_field=source_field,
        value=item.value,
        dest_trace_id=dest.id,
        dest_operation=templates.get(dest.id, f"{dest.method} {dest.path}"),
        dest_location=item.location,
        dest_key=dest_key,
        dest_param=dest_param,
        confidence=confidence,  # type: ignore[arg-type]
        evidence_trace_ids=evidence,
        note=note,
    )


def operation_dependencies(deps: list[DependencyInstance]) -> list[dict]:
    """Aggregate instance dependencies to operation-level edges (evidence merged)."""
    grouped: dict[tuple[str, str, str], dict] = {}
    for d in deps:
        key = (d.source_operation, d.dest_operation, d.dest_param)
        g = grouped.setdefault(
            key,
            {
                "source_operation": d.source_operation,
                "dest_operation": d.dest_operation,
                "dest_param": d.dest_param,
                "dest_locations": set(),
                "source_paths": set(),
                "confidence": d.confidence,
                "evidence": set(),
                "instances": 0,
                "notes": set(),
            },
        )
        g["dest_locations"].add(d.dest_location)
        if d.source_path:
            g["source_paths"].add(d.source_path)
        g["evidence"].update(d.evidence_trace_ids)
        g["instances"] += 1
        g["notes"].add(d.note)
        if _confidence_rank(d.confidence) < _confidence_rank(g["confidence"]):
            g["confidence"] = d.confidence
    out = []
    for g in grouped.values():
        g["dest_locations"] = sorted(g["dest_locations"])
        g["source_paths"] = sorted(g["source_paths"])
        g["evidence"] = sorted(g["evidence"])
        g["notes"] = sorted(g["notes"])
        out.append(g)
    return out
