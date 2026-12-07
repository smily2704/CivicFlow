"""Executable HTTPX client generation from a reconstructed workflow graph.

The generator only emits parameter bindings that carry OBSERVED/INFERRED
evidence. AMBIGUOUS bindings are never guessed: the affected operation (and
anything downstream of it) is skipped and reported instead.
"""
from __future__ import annotations

import json
import textwrap
import time
import uuid
from typing import Any
from urllib.parse import unquote

from app import config
from app.models.schemas import (
    DependencyInstance,
    GeneratedClient,
    Trace,
    WorkflowGraph,
)

CONFIRMED = ("OBSERVED", "INFERRED")


def _rank(c: str) -> int:
    return {"OBSERVED": 3, "INFERRED": 2, "AMBIGUOUS": 1, "UNCONFIRMED": 0}.get(c, 0)


def _sanitize(name: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in (name or "value"))
    if not cleaned or cleaned[0].isdigit():
        cleaned = "v_" + cleaned
    return cleaned


def _binding_key(d: DependencyInstance) -> tuple[str, str]:
    if d.dest_location == "path":
        return ("path", d.dest_param)
    if d.dest_location == "query":
        return ("query", d.dest_param)
    return ("body", d.dest_key)  # body keys are keyed by JSON path


def generate_client(
    traces: list[Trace],
    graph: WorkflowGraph,
    deps: list[DependencyInstance],
    session: str,
    filename: str = "court_case_client.py",
) -> GeneratedClient:
    traces_by_id = {t.id: t for t in traces}
    nodes = {n.id: n for n in graph.nodes}
    order = [op for op in graph.order if op in nodes]

    # ------------------------------------------------------------------ #
    # 1. Decide which operations can be generated honestly.
    # ------------------------------------------------------------------ #
    skipped: dict[str, str] = {}
    for d in deps:
        if d.confidence == "AMBIGUOUS":
            skipped.setdefault(
                d.dest_operation,
                f"ambiguous dependency for parameter '{d.dest_param}' ({d.note}); refusing to guess",
            )

    bindings: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}
    confirmed = [
        d
        for d in deps
        if d.confidence in CONFIRMED and d.source_operation != d.dest_operation
    ]
    confirmed.sort(key=lambda d: (d.dest_trace_id, -_rank(d.confidence)))

    for d in confirmed:
        if d.source_operation not in nodes or d.dest_operation not in nodes:
            continue
        op_binds = bindings.setdefault(d.dest_operation, {})
        key = _binding_key(d)
        existing = op_binds.get(key)
        record = {
            "var": _sanitize(d.source_field or d.dest_param),
            "source_field": d.source_field,
            "source_operation": d.source_operation,
            "source_path": d.source_path,
            "confidence": d.confidence,
            "evidence": d.evidence_trace_ids,
            "note": d.note,
            "dest_location": d.dest_location,
            "dest_key": d.dest_key,
            "dest_param": d.dest_param,
        }
        if existing is None:
            op_binds[key] = record
        else:
            existing["evidence"] = sorted(set(existing["evidence"]) | set(d.evidence_trace_ids))
            if _rank(d.confidence) > _rank(existing["confidence"]):
                existing["confidence"] = d.confidence
                existing["source_operation"] = d.source_operation
                existing["source_path"] = d.source_path
                existing["source_field"] = d.source_field

    # Propagate skips: operations that need a skipped operation cannot run.
    changed = True
    while changed:
        changed = False
        for op, op_binds in bindings.items():
            if op in skipped:
                continue
            for rec in op_binds.values():
                if rec["source_operation"] in skipped:
                    skipped[op] = f"depends on skipped operation '{rec['source_operation']}'"
                    changed = True
                    break
            if op in skipped:
                continue
            # Source must be scheduled before the destination.
            if op in order:
                for rec in op_binds.values():
                    src = rec["source_operation"]
                    if src in order and order.index(src) >= order.index(op):
                        skipped[op] = f"dependency on '{src}' cannot be scheduled before this operation"
                        changed = True
                        break

    runnable = [op for op in order if op not in skipped]

    # ------------------------------------------------------------------ #
    # 2. Which values must each operation extract for later steps?
    # ------------------------------------------------------------------ #
    extractions: dict[str, list[dict[str, str]]] = {}
    for d in confirmed:
        if d.source_operation in skipped or d.dest_operation in skipped:
            continue
        if d.source_operation not in runnable:
            continue
        bucket = extractions.setdefault(d.source_operation, [])
        existing = next((e for e in bucket if e["field"] == d.source_field), None)
        if existing is None:
            bucket.append(
                {
                    "field": d.source_field,
                    "path": d.source_path,
                    "from": d.dest_operation,
                    "confidence": d.confidence,
                    "evidence": ",".join(d.evidence_trace_ids),
                }
            )

    # ------------------------------------------------------------------ #
    # 3. Render the code.
    # ------------------------------------------------------------------ #
    steps_code: list[str] = []
    bindings_out: list[dict[str, Any]] = []
    for idx, op in enumerate(runnable, start=1):
        node = nodes[op]
        sample = traces_by_id.get(node.sample_trace_id or "")
        if sample is None:
            continue
        op_binds = bindings.get(op, {})
        for (loc, key), rec in sorted(op_binds.items()):
            bindings_out.append({"operation": op, "location": loc, "param": key, **rec})
        steps_code.append(_render_step(idx, op, sample, op_binds, extractions.get(op, [])))

    expected_keys: dict[str, list[str]] = {}
    for op in runnable:
        node = nodes[op]
        sample = traces_by_id.get(node.sample_trace_id or "")
        if sample is None:
            continue
        data = _try_json(sample.response_body)
        if isinstance(data, dict):
            expected_keys[op] = sorted(data.keys())

    generated_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    header = _HEADER.format(
        session=session,
        n_ops=len(runnable),
        generated_at=generated_at,
        filename=filename,
        base_url=config.default_base_url(),
    )
    expected_block = "EXPECTED_KEYS: dict[str, list[str]] = " + json.dumps(expected_keys, indent=4)
    skipped_block = "SKIPPED_OPERATIONS: dict[str, str] = " + json.dumps(skipped, indent=4)

    code = (
        header
        + "\n"
        + _HELPERS
        + "\n"
        + expected_block
        + "\n\n"
        + skipped_block
        + "\n\n"
        + _RUN_PREFIX
        + "\n".join(steps_code)
        + "\n"
        + _RUN_SUFFIX
        + f"\nSESSION = {session!r}\n"
        + _MAIN
    )

    readme = _render_readme(session, filename, runnable, skipped, bindings_out, generated_at)
    return GeneratedClient(
        filename=filename,
        path=str(config.generated_dir() / filename),
        code=code,
        readme=readme,
        operations=runnable,
        skipped=[f"{op}: {reason}" for op, reason in sorted(skipped.items())],
        bindings=bindings_out,
    )


# --------------------------------------------------------------------------- #
def _try_json(text: str | None) -> Any:
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _path_expr(template: str, sample_path: str, path_binds: dict[str, str]) -> str:
    t_parts = template.split("/")
    s_parts = sample_path.split("/")
    out: list[str] = []
    bound = False
    for i, seg in enumerate(t_parts):
        if seg.startswith("{") and seg.endswith("}"):
            field = seg[1:-1]
            if field in path_binds:
                bound = True
                out.append("{" + f"ctx['{path_binds[field]}']" + "}")
            else:
                out.append(unquote(s_parts[i]) if i < len(s_parts) else field)
        else:
            out.append(seg)
    joined = "/".join(out)
    if not bound:
        return json.dumps(joined)
    return 'f"' + joined.replace('"', '\\"') + '"'


def _render_value(value: Any, path: str, body_binds: dict[str, str], var_names: dict[str, str]) -> str:
    if path in body_binds:
        return f"ctx['{body_binds[path]}']"
    if isinstance(value, dict):
        inner = ", ".join(
            f"{json.dumps(k)}: {_render_value(v, f'{path}.{k}', body_binds, var_names)}"
            for k, v in value.items()
        )
        return "{" + inner + "}"
    if isinstance(value, list):
        inner = ", ".join(
            _render_value(v, f"{path}[{i}]", body_binds, var_names) for i, v in enumerate(value)
        )
        return "[" + inner + "]"
    return json.dumps(value)


def _render_step(
    idx: int,
    op: str,
    sample: Trace,
    op_binds: dict[tuple[str, str], dict[str, Any]],
    extractions: list[dict[str, str]],
) -> str:
    method, _, template = op.partition(" ")
    path_binds = {k[1]: v["var"] for k, v in op_binds.items() if k[0] == "path"}
    query_binds = {k[1]: v["var"] for k, v in op_binds.items() if k[0] == "query"}
    body_binds = {k[1]: v["var"] for k, v in op_binds.items() if k[0] == "body"}

    path_expr = _path_expr(template, sample.path, path_binds)

    lines: list[str] = []
    lines.append(f"        # --- Step {idx}: {op} " + "-" * max(4, 60 - len(op)))
    for (loc, key), rec in sorted(op_binds.items()):
        target = f"{loc}:{key}"
        lines.append(
            f"        #   {target} <- {rec['source_operation']} {rec['source_path']} "
            f"[{rec['confidence']}] evidence={','.join(rec['evidence'][:6])}"
        )
        if rec["note"]:
            lines.append(f"        #        {rec['note']}")
    if any(v["var"] == "session_id" for v in op_binds.values()):
        lines.append("        #   session state preserved via bound session identifier")

    lines.append("        t0 = time.perf_counter()")

    kwargs: list[str] = [path_expr]
    query = dict(sample.query)
    if query:
        parts = []
        for k in sorted(query):
            if k in query_binds:
                parts.append(f"{json.dumps(k)}: ctx['{query_binds[k]}']")
            else:
                parts.append(f"{json.dumps(k)}: {json.dumps(query[k])}")
        kwargs.append("params={" + ", ".join(parts) + "}")

    body = _try_json(sample.request_body)
    if isinstance(body, (dict, list)):
        rendered = _render_value(body, "$", body_binds, {})
        kwargs.append(f"json={rendered}")

    fn = {"GET": "get", "POST": "post", "PUT": "put", "PATCH": "patch", "DELETE": "delete"}.get(
        method.upper(), "request"
    )
    if fn == "request":
        call = f"client.request({json.dumps(method)}, " + ", ".join(kwargs) + ")"
    else:
        call = f"client.{fn}(" + ", ".join(kwargs) + ")"
    lines.append(f"        resp = {call}")
    lines.append("        ms = round((time.perf_counter() - t0) * 1000, 2)")
    lines.append(f'        data = _expect(resp, {json.dumps(op)})')

    extracted_parts = []
    for ex in extractions:
        if not ex["path"]:
            continue
        lines.append(
            f"        # extracted for later steps: {ex['field']} <- {ex['path']} "
            f"(used by {ex['from']}, {ex['confidence']})"
        )
        lines.append(
            f"        ctx[{json.dumps(ex['field'])}] = _extract(data, {json.dumps(ex['path'])}, {json.dumps(op)})"
        )
        extracted_parts.append(f"{json.dumps(ex['field'])}: str(ctx[{json.dumps(ex['field'])}])")

    lines.append(
        f"        missing = [k for k in EXPECTED_KEYS.get({json.dumps(op)}, []) if k not in data]"
    )
    lines.append(
        f'        if missing:\n'
        f'            errors.append({json.dumps(op)} + ": missing expected fields " + ", ".join(missing))'
    )
    extracted_expr = "{" + ", ".join(extracted_parts) + "}" if extracted_parts else "{}"
    lines.append("        steps.append({")
    lines.append(f"            'step': {idx},")
    lines.append(f"            'operation': {json.dumps(op)},")
    lines.append("            'ok': True,")
    lines.append("            'http_status': resp.status_code,")
    lines.append("            'latency_ms': ms,")
    lines.append(f"            'extracted': {extracted_expr},")
    lines.append("            'schema_ok': not missing,")
    lines.append("            'error': None,")
    lines.append("        })")
    return textwrap.indent("\n".join(lines) + "\n", "    ")


# --------------------------------------------------------------------------- #
_HEADER = '''#!/usr/bin/env python3
"""CIVICFLOW generated HTTPX client.

Workflow session : {session}
Operations        : {n_ops}
Generated         : {generated_at}

Every parameter binding in this file is backed by captured evidence: the source
operation, the JSON path inside its response, the confidence category and the
trace identifiers that support it. AMBIGUOUS bindings are never guessed - any
operation that would require one is listed in SKIPPED_OPERATIONS instead.

Run:
    python {filename} --base-url {base_url}
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

import httpx

BASE_URL = {base_url!r}
TIMEOUT = 15.0
'''

_HELPERS = '''

class WorkflowError(RuntimeError):
    """Raised when a workflow step fails (HTTP error or invalid body)."""


class ExtractionError(WorkflowError):
    """Raised when an expected value cannot be extracted from a response."""


def _extract(data: Any, path: str, operation: str) -> Any:
    """Extract a value using a JSONPath subset: $.a.b[0].c"""
    import re

    if not path or path == "$":
        return data
    cur = data
    for key, index in re.findall(r"\\.([A-Za-z0-9_\\-]+)|\\[(\\d+)\\]", path):
        if key:
            if not isinstance(cur, dict) or key not in cur:
                raise ExtractionError(f"{operation}: cannot extract {path!r} - missing {key!r}")
            cur = cur[key]
        else:
            n = int(index)
            if not isinstance(cur, list) or len(cur) <= n:
                raise ExtractionError(f"{operation}: cannot extract {path!r} - index {n} out of range")
            cur = cur[n]
    return cur


def _expect(resp: httpx.Response, operation: str) -> Any:
    if resp.status_code >= 400:
        raise WorkflowError(f"{operation} -> HTTP {resp.status_code}: {resp.text[:300]}")
    try:
        return resp.json()
    except Exception as exc:
        raise WorkflowError(f"{operation} returned a non-JSON body: {exc}") from exc
'''

_RUN_PREFIX = '''

def run(base_url: str = BASE_URL, timeout: float = TIMEOUT) -> dict[str, Any]:
    """Execute the reconstructed workflow and return a structured report."""
    steps: list[dict[str, Any]] = []
    errors: list[str] = []
    ctx: dict[str, Any] = {}
    started = time.perf_counter()
    try:
        with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, follow_redirects=False) as client:
'''

_RUN_SUFFIX = '''
    except WorkflowError as exc:
        errors.append(str(exc))
    except Exception as exc:  # noqa: BLE001 - report, do not hide
        errors.append(f"unexpected failure: {exc}")
    total_ms = round((time.perf_counter() - started) * 1000, 2)
    failed = [s for s in steps if not s.get("ok")]
    if failed:
        status = "failed"
    elif errors:
        status = "partial"
    else:
        status = "success"
    return {
        "status": status,
        "session": SESSION,
        "steps": steps,
        "errors": errors,
        "total_latency_ms": total_ms,
    }
'''

_MAIN = '''

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CIVICFLOW generated workflow client")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--timeout", type=float, default=TIMEOUT)
    args = parser.parse_args()
    result = run(base_url=args.base_url, timeout=args.timeout)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["status"] == "success" else 1)
'''


def _render_readme(
    session: str,
    filename: str,
    operations: list[str],
    skipped: dict[str, str],
    bindings: list[dict[str, Any]],
    generated_at: str,
) -> str:
    lines = [
        f"# Generated client: `{filename}`",
        "",
        f"* Workflow session: `{session}`",
        f"* Generated: {generated_at}",
        f"* Operations: {len(operations)}",
        "",
        "## Run",
        "",
        "```powershell",
        f"python {filename} --base-url http://127.0.0.1:8000",
        "```",
        "",
        "The process exits with code `0` only when every step succeeded.",
        "",
        "## Execution order",
        "",
    ]
    for i, op in enumerate(operations, 1):
        lines.append(f"{i}. `{op}`")
    if skipped:
        lines += ["", "## Skipped operations (never guessed)", ""]
        for op, reason in skipped.items():
            lines.append(f"- `{op}` - {reason}")
    lines += ["", "## Evidence-backed parameter bindings", ""]
    if bindings:
        lines.append("| Operation | Parameter | Source operation | Source JSON path | Confidence | Evidence traces |")
        lines.append("|---|---|---|---|---|---|")
        for b in bindings:
            lines.append(
                f"| `{b['operation']}` | `{b['location']}:{b['param']}` | `{b['source_operation']}` "
                f"| `{b['source_path']}` | {b['confidence']} | {', '.join(b['evidence'][:4])} |"
            )
    else:
        lines.append("_No dynamic bindings were required._")
    lines += [
        "",
        "## Notes",
        "",
        "- Timeouts, HTTP error handling and JSON extraction failures are built in.",
        "- `EXPECTED_KEYS` records the response shape observed at capture time;",
        "  mismatches are reported as `schema_ok: false` during replay (schema drift signal).",
        "- This client was generated from observed traffic only; review before production use.",
        "",
    ]
    return "\n".join(lines)
