"""Replay of a generated HTTPX client against the demo portal."""
from __future__ import annotations

import importlib.util
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from app.models.schemas import ReplayReport, ReplayStep


def _load_module(path: str) -> Any:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"generated client not found: {path}")
    name = "civicflow_generated_" + uuid.uuid4().hex[:8]
    spec = importlib.util.spec_from_file_location(name, str(p))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load generated client: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def run_client(client_path: str, base_url: str) -> ReplayReport:
    """Execute the generated client and record actual results."""
    created = time.time()
    steps: list[ReplayStep] = []
    errors: list[str] = []
    status: str = "failed"
    total_ms = 0.0
    try:
        module = _load_module(client_path)
        result = module.run(base_url=base_url)
        status = result.get("status", "failed")
        errors = list(result.get("errors", []))
        total_ms = float(result.get("total_latency_ms", 0.0))
        for raw in result.get("steps", []):
            steps.append(
                ReplayStep(
                    step=int(raw.get("step", 0)),
                    operation=str(raw.get("operation", "")),
                    ok=bool(raw.get("ok", False)),
                    http_status=raw.get("http_status"),
                    latency_ms=raw.get("latency_ms"),
                    extracted={k: str(v) for k, v in (raw.get("extracted") or {}).items()},
                    schema_ok=raw.get("schema_ok"),
                    error=raw.get("error"),
                )
            )
    except Exception as exc:  # noqa: BLE001 - the failure itself is the result
        errors.append(f"{type(exc).__name__}: {exc}")
        status = "failed"

    successful = sum(1 for s in steps if s.ok)
    failed = len(steps) - successful
    schema_failures = sum(1 for s in steps if s.schema_ok is False)
    extraction_failures = sum(
        1 for s in steps if s.error and "extract" in str(s.error).lower()
    )
    if steps and failed == 0 and not errors:
        status = "success"
    elif steps and successful > 0:
        status = "partial"
    else:
        status = "failed"

    return ReplayReport(
        id="replay_" + uuid.uuid4().hex[:12],
        created_at=created,
        client=str(client_path),
        base_url=base_url,
        status=status,  # type: ignore[arg-type]
        total_steps=len(steps),
        successful_steps=successful,
        failed_steps=failed,
        schema_failures=schema_failures,
        extraction_failures=extraction_failures,
        total_latency_ms=round(total_ms, 2),
        steps=steps,
        errors=errors,
    )
