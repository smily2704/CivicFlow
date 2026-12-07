"""JSON schema drift detection."""
from __future__ import annotations

import time
import uuid
from typing import Any

from app.capture.normalizer import flatten_json
from app.models.schemas import DriftReport, ReplacementCandidate, SchemaChange


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "dict"
    return type(value).__name__


def _category(name: str) -> str:
    if name in ("int", "float"):
        return "number"
    if name in ("list", "dict"):
        return "structure"
    return name


def infer_schema(obj: Any) -> dict[str, str]:
    """path -> type name. Lists are collapsed to a single `[*]` element entry."""
    out: dict[str, str] = {}

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            out[path] = "dict"
            for k, v in value.items():
                walk(v, f"{path}.{k}")
        elif isinstance(value, list):
            out[path] = "list"
            for v in value:
                walk(v, f"{path}[*]")
        else:
            out[path] = _type_name(value)

    walk(obj, "$")
    return out


def _required_paths(baseline: dict[str, Any]) -> set[str]:
    """Top-level fields of the baseline are treated as required."""
    if isinstance(baseline, dict):
        return {f"$.{k}" for k in baseline.keys()}
    return {"$"}


def diff_schemas(
    baseline: Any, current: Any, baseline_values: Any = None, current_values: Any = None
) -> tuple[list[SchemaChange], list[ReplacementCandidate], list[str]]:
    base_schema = infer_schema(baseline)
    cur_schema = infer_schema(current)
    required = _required_paths(baseline)

    changes: list[SchemaChange] = []
    missing_required: list[str] = []

    for path in sorted(base_schema):
        if path not in cur_schema:
            is_required = path in required
            changes.append(
                SchemaChange(
                    path=path,
                    change="removed",
                    baseline_type=base_schema[path],
                    current_type=None,
                    required=is_required,
                    detail="required top-level field missing" if is_required else "field removed",
                )
            )
            if is_required:
                missing_required.append(path)
        elif base_schema[path] != cur_schema[path]:
            if _category(base_schema[path]) == _category(cur_schema[path]):
                change = "type_changed"
                detail = f"type changed from {base_schema[path]} to {cur_schema[path]}"
            else:
                change = "structure_changed"
                detail = f"structure changed from {base_schema[path]} to {cur_schema[path]}"
            changes.append(
                SchemaChange(
                    path=path,
                    change=change,
                    baseline_type=base_schema[path],
                    current_type=cur_schema[path],
                    required=path in required,
                    detail=detail,
                )
            )

    for path in sorted(cur_schema):
        if path not in base_schema:
            changes.append(
                SchemaChange(
                    path=path,
                    change="added",
                    baseline_type=None,
                    current_type=cur_schema[path],
                    required=False,
                    detail="new field appeared",
                )
            )

    # Replacement candidates: a removed field and an added field carrying the
    # exact same scalar value. Never assumed to be semantically identical.
    replacements: list[ReplacementCandidate] = []
    base_vals = flatten_json(baseline_values if baseline_values is not None else baseline)
    cur_vals = flatten_json(current_values if current_values is not None else current)
    removed = [c.path for c in changes if c.change == "removed"]
    added = [c.path for c in changes if c.change == "added"]
    for r_path in removed:
        r_val = base_vals.get(r_path)
        if isinstance(r_val, (dict, list)) or r_val is None:
            continue
        for a_path in added:
            if cur_vals.get(a_path) == r_val:
                replacements.append(
                    ReplacementCandidate(
                        removed_path=r_path,
                        added_path=a_path,
                        same_value=True,
                        requires_human_review=True,
                        note=(
                            f"Both fields hold {r_val!r}, but the names differ. "
                            "Do not assume identical meaning - human review required."
                        ),
                    )
                )
    return changes, replacements, missing_required


def build_drift_report(
    baseline: Any,
    current: Any,
    operation: str | None = None,
    impacts: list[Any] | None = None,
) -> DriftReport:
    changes, replacements, missing_required = diff_schemas(baseline, current)
    impacts = impacts or []
    summary_parts = [
        f"{sum(1 for c in changes if c.change == 'removed')} removed",
        f"{sum(1 for c in changes if c.change == 'added')} added",
        f"{sum(1 for c in changes if c.change == 'type_changed')} type changed",
        f"{sum(1 for c in changes if c.change == 'structure_changed')} structure changed",
    ]
    if missing_required:
        summary_parts.append(f"{len(missing_required)} required fields missing")
    summary = "Schema drift: " + ", ".join(summary_parts) + "."
    if replacements:
        summary += f" {len(replacements)} possible replacement(s) detected - human review required."
    if impacts:
        summary += f" {len(impacts)} downstream operation(s) affected."
    return DriftReport(
        id="drift_" + uuid.uuid4().hex[:12],
        created_at=time.time(),
        operation=operation,
        changes=changes,
        replacements=replacements,
        missing_required=missing_required,
        impacts=list(impacts),
        summary=summary,
        requires_human_review=bool(replacements or missing_required or impacts),
    )
