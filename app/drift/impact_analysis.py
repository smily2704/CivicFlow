"""Downstream impact analysis for schema drift."""
from __future__ import annotations

import re
from typing import Any

from app.inference.workflow_graph import downstream_of
from app.models.schemas import DependencyInstance, ImpactItem, SchemaChange, WorkflowGraph

_INDEX_RE = re.compile(r"\[\d+\]")


def _norm(path: str) -> str:
    return _INDEX_RE.sub("[]", path or "")


def path_affected(source_path: str, changed_path: str) -> bool:
    """True when a change at ``changed_path`` invalidates ``source_path``."""
    if not source_path or not changed_path:
        return False
    src, chg = _norm(source_path), _norm(changed_path)
    if src == chg:
        return True
    return src.startswith(chg + ".") or src.startswith(chg + "[")


def analyze_impacts(
    changes: list[SchemaChange],
    graph: WorkflowGraph | None,
    deps: list[DependencyInstance] | list[dict[str, Any]],
    replacements: list[Any] | None = None,
) -> list[ImpactItem]:
    impacts: list[ImpactItem] = []
    replacement_notes: dict[str, str] = {}
    for r in replacements or []:
        rd = r.model_dump() if hasattr(r, "model_dump") else r
        replacement_notes.setdefault(rd["removed_path"], rd.get("note", ""))

    dep_dicts = [d.model_dump() if hasattr(d, "model_dump") else d for d in deps]

    for change in changes:
        if change.change == "added":
            continue
        consumers = sorted(
            {
                d["dest_operation"]
                for d in dep_dicts
                if path_affected(d.get("source_path", ""), change.path)
            }
        )
        downstream: list[str] = []
        for op in consumers:
            if graph is not None:
                downstream.extend(downstream_of(graph, op))
            if op not in downstream:
                downstream.append(op)
        downstream = sorted(set(downstream))

        if not consumers:
            impacts.append(
                ImpactItem(
                    operation=change.path,
                    affected_field=change.path,
                    change=change.change,
                    severity="LOW",
                    breaks=False,
                    downstream=[],
                    detail="no observed consumer of this field; no workflow step depends on it",
                )
            )
            continue

        if change.change == "removed":
            severity, breaks = "HIGH", True
            detail = (
                f"extraction of {change.path} will fail in: " + ", ".join(consumers)
            )
        elif change.change == "structure_changed":
            severity, breaks = "HIGH", True
            detail = f"structure of {change.path} changed; extraction paths break in: " + ", ".join(consumers)
        else:
            severity, breaks = "MEDIUM", False
            detail = f"type of {change.path} changed ({change.baseline_type} -> {change.current_type}); consumers may misbehave: " + ", ".join(consumers)

        note = replacement_notes.get(change.path)
        if note:
            detail += f" | possible replacement detected: {note}"

        impacts.append(
            ImpactItem(
                operation=", ".join(consumers),
                affected_field=change.path,
                change=change.change,
                severity=severity,  # type: ignore[arg-type]
                breaks=breaks,
                downstream=downstream,
                detail=detail,
            )
        )
    return impacts
