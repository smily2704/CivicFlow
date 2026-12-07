#!/usr/bin/env python3
"""CIVICFLOW generated HTTPX client.

Workflow session : smoke
Operations        : 6
Generated         : 2026-12-07T12:27:43

Every parameter binding in this file is backed by captured evidence: the source
operation, the JSON path inside its response, the confidence category and the
trace identifiers that support it. AMBIGUOUS bindings are never guessed - any
operation that would require one is listed in SKIPPED_OPERATIONS instead.

Run:
    python court_case_client.py --base-url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

import httpx

BASE_URL = 'http://127.0.0.1:8000'
TIMEOUT = 15.0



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
    for key, index in re.findall(r"\.([A-Za-z0-9_\-]+)|\[(\d+)\]", path):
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

EXPECTED_KEYS: dict[str, list[str]] = {
    "POST /demo-api/session": [
        "issued_at",
        "note",
        "session_id",
        "synthetic"
    ],
    "GET /demo-api/cases/search": [
        "count",
        "results"
    ],
    "GET /demo-api/cases/{case_id}": [
        "case_id",
        "case_number",
        "court",
        "parties",
        "status"
    ],
    "GET /demo-api/cases/{case_id}/history": [
        "case_id",
        "hearings"
    ],
    "GET /demo-api/cases/{case_id}/orders/latest": [
        "case_id",
        "date",
        "order_id",
        "summary"
    ],
    "POST /demo-api/cases/{case_id}/notes": [
        "author",
        "case_id",
        "note_id",
        "order_id",
        "saved"
    ]
}

SKIPPED_OPERATIONS: dict[str, str] = {}



def run(base_url: str = BASE_URL, timeout: float = TIMEOUT) -> dict[str, Any]:
    """Execute the reconstructed workflow and return a structured report."""
    steps: list[dict[str, Any]] = []
    errors: list[str] = []
    ctx: dict[str, Any] = {}
    started = time.perf_counter()
    try:
        with httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout, follow_redirects=False) as client:
            # --- Step 1: POST /demo-api/session --------------------------------------
            t0 = time.perf_counter()
            resp = client.post("/demo-api/session", json={})
            ms = round((time.perf_counter() - t0) * 1000, 2)
            data = _expect(resp, "POST /demo-api/session")
            # extracted for later steps: session_id <- $.session_id (used by GET /demo-api/cases/{case_id}/orders/latest, OBSERVED)
            ctx["session_id"] = _extract(data, "$.session_id", "POST /demo-api/session")
            missing = [k for k in EXPECTED_KEYS.get("POST /demo-api/session", []) if k not in data]
            if missing:
                errors.append("POST /demo-api/session" + ": missing expected fields " + ", ".join(missing))
            steps.append({
                'step': 1,
                'operation': "POST /demo-api/session",
                'ok': True,
                'http_status': resp.status_code,
                'latency_ms': ms,
                'extracted': {"session_id": str(ctx["session_id"])},
                'schema_ok': not missing,
                'error': None,
            })

            # --- Step 2: GET /demo-api/cases/search ----------------------------------
            #   query:sid <- POST /demo-api/session $.session_id [OBSERVED] evidence=tr_fc41de216815,tr_a1abaaf07d0d
            #        single preceding producer
            #   session state preserved via bound session identifier
            t0 = time.perf_counter()
            resp = client.get("/demo-api/cases/search", params={"case_number": "WP-2026-1042", "sid": ctx['session_id']})
            ms = round((time.perf_counter() - t0) * 1000, 2)
            data = _expect(resp, "GET /demo-api/cases/search")
            # extracted for later steps: case_id <- $.results[0].case_id (used by GET /demo-api/cases/{case_id}, OBSERVED)
            ctx["case_id"] = _extract(data, "$.results[0].case_id", "GET /demo-api/cases/search")
            missing = [k for k in EXPECTED_KEYS.get("GET /demo-api/cases/search", []) if k not in data]
            if missing:
                errors.append("GET /demo-api/cases/search" + ": missing expected fields " + ", ".join(missing))
            steps.append({
                'step': 2,
                'operation': "GET /demo-api/cases/search",
                'ok': True,
                'http_status': resp.status_code,
                'latency_ms': ms,
                'extracted': {"case_id": str(ctx["case_id"])},
                'schema_ok': not missing,
                'error': None,
            })

            # --- Step 3: GET /demo-api/cases/{case_id} -------------------------------
            #   path:case_id <- GET /demo-api/cases/search $.results[0].case_id [OBSERVED] evidence=tr_a1abaaf07d0d,tr_3d8ecf34d817
            #        single preceding producer
            #   query:sid <- POST /demo-api/session $.session_id [OBSERVED] evidence=tr_fc41de216815,tr_3d8ecf34d817
            #        single preceding producer
            #   session state preserved via bound session identifier
            t0 = time.perf_counter()
            resp = client.get(f"/demo-api/cases/{ctx['case_id']}", params={"sid": ctx['session_id']})
            ms = round((time.perf_counter() - t0) * 1000, 2)
            data = _expect(resp, "GET /demo-api/cases/{case_id}")
            # extracted for later steps: case_id <- $.case_id (used by GET /demo-api/cases/{case_id}/history, OBSERVED)
            ctx["case_id"] = _extract(data, "$.case_id", "GET /demo-api/cases/{case_id}")
            missing = [k for k in EXPECTED_KEYS.get("GET /demo-api/cases/{case_id}", []) if k not in data]
            if missing:
                errors.append("GET /demo-api/cases/{case_id}" + ": missing expected fields " + ", ".join(missing))
            steps.append({
                'step': 3,
                'operation': "GET /demo-api/cases/{case_id}",
                'ok': True,
                'http_status': resp.status_code,
                'latency_ms': ms,
                'extracted': {"case_id": str(ctx["case_id"])},
                'schema_ok': not missing,
                'error': None,
            })

            # --- Step 4: GET /demo-api/cases/{case_id}/history -----------------------
            #   path:case_id <- GET /demo-api/cases/{case_id} $.case_id [OBSERVED] evidence=tr_3d8ecf34d817,tr_a1abaaf07d0d,tr_d34ca6292e77
            #        value propagated through 2 responses; nearest producer selected
            #   query:sid <- POST /demo-api/session $.session_id [OBSERVED] evidence=tr_fc41de216815,tr_d34ca6292e77
            #        single preceding producer
            #   session state preserved via bound session identifier
            t0 = time.perf_counter()
            resp = client.get(f"/demo-api/cases/{ctx['case_id']}/history", params={"sid": ctx['session_id']})
            ms = round((time.perf_counter() - t0) * 1000, 2)
            data = _expect(resp, "GET /demo-api/cases/{case_id}/history")
            # extracted for later steps: case_id <- $.case_id (used by GET /demo-api/cases/{case_id}/orders/latest, OBSERVED)
            ctx["case_id"] = _extract(data, "$.case_id", "GET /demo-api/cases/{case_id}/history")
            missing = [k for k in EXPECTED_KEYS.get("GET /demo-api/cases/{case_id}/history", []) if k not in data]
            if missing:
                errors.append("GET /demo-api/cases/{case_id}/history" + ": missing expected fields " + ", ".join(missing))
            steps.append({
                'step': 4,
                'operation': "GET /demo-api/cases/{case_id}/history",
                'ok': True,
                'http_status': resp.status_code,
                'latency_ms': ms,
                'extracted': {"case_id": str(ctx["case_id"])},
                'schema_ok': not missing,
                'error': None,
            })

            # --- Step 5: GET /demo-api/cases/{case_id}/orders/latest -----------------
            #   path:case_id <- GET /demo-api/cases/{case_id}/history $.case_id [OBSERVED] evidence=tr_d34ca6292e77,tr_3d8ecf34d817,tr_a1abaaf07d0d,tr_2e13cfd14851
            #        value propagated through 3 responses; nearest producer selected
            #   query:sid <- POST /demo-api/session $.session_id [OBSERVED] evidence=tr_fc41de216815,tr_2e13cfd14851
            #        single preceding producer
            #   session state preserved via bound session identifier
            t0 = time.perf_counter()
            resp = client.get(f"/demo-api/cases/{ctx['case_id']}/orders/latest", params={"sid": ctx['session_id']})
            ms = round((time.perf_counter() - t0) * 1000, 2)
            data = _expect(resp, "GET /demo-api/cases/{case_id}/orders/latest")
            # extracted for later steps: case_id <- $.case_id (used by POST /demo-api/cases/{case_id}/notes, OBSERVED)
            ctx["case_id"] = _extract(data, "$.case_id", "GET /demo-api/cases/{case_id}/orders/latest")
            # extracted for later steps: order_id <- $.order_id (used by POST /demo-api/cases/{case_id}/notes, OBSERVED)
            ctx["order_id"] = _extract(data, "$.order_id", "GET /demo-api/cases/{case_id}/orders/latest")
            missing = [k for k in EXPECTED_KEYS.get("GET /demo-api/cases/{case_id}/orders/latest", []) if k not in data]
            if missing:
                errors.append("GET /demo-api/cases/{case_id}/orders/latest" + ": missing expected fields " + ", ".join(missing))
            steps.append({
                'step': 5,
                'operation': "GET /demo-api/cases/{case_id}/orders/latest",
                'ok': True,
                'http_status': resp.status_code,
                'latency_ms': ms,
                'extracted': {"case_id": str(ctx["case_id"]), "order_id": str(ctx["order_id"])},
                'schema_ok': not missing,
                'error': None,
            })

            # --- Step 6: POST /demo-api/cases/{case_id}/notes ------------------------
            #   body:$.case_id <- GET /demo-api/cases/{case_id}/orders/latest $.case_id [OBSERVED] evidence=tr_2e13cfd14851,tr_d34ca6292e77,tr_3d8ecf34d817,tr_a1abaaf07d0d,tr_4715e1da630b
            #        value propagated through 4 responses; nearest producer selected
            #   body:$.order_id <- GET /demo-api/cases/{case_id}/orders/latest $.order_id [OBSERVED] evidence=tr_2e13cfd14851,tr_4715e1da630b
            #        single preceding producer
            #   path:case_id <- GET /demo-api/cases/{case_id}/orders/latest $.case_id [OBSERVED] evidence=tr_2e13cfd14851,tr_d34ca6292e77,tr_3d8ecf34d817,tr_a1abaaf07d0d,tr_4715e1da630b
            #        value propagated through 4 responses; nearest producer selected
            #   query:sid <- POST /demo-api/session $.session_id [OBSERVED] evidence=tr_fc41de216815,tr_4715e1da630b
            #        single preceding producer
            #   session state preserved via bound session identifier
            t0 = time.perf_counter()
            resp = client.post(f"/demo-api/cases/{ctx['case_id']}/notes", params={"sid": ctx['session_id']}, json={"case_id": ctx['case_id'], "order_id": ctx['order_id'], "note": "Auto-captured demo note", "author": "***REDACTED***"})
            ms = round((time.perf_counter() - t0) * 1000, 2)
            data = _expect(resp, "POST /demo-api/cases/{case_id}/notes")
            missing = [k for k in EXPECTED_KEYS.get("POST /demo-api/cases/{case_id}/notes", []) if k not in data]
            if missing:
                errors.append("POST /demo-api/cases/{case_id}/notes" + ": missing expected fields " + ", ".join(missing))
            steps.append({
                'step': 6,
                'operation': "POST /demo-api/cases/{case_id}/notes",
                'ok': True,
                'http_status': resp.status_code,
                'latency_ms': ms,
                'extracted': {},
                'schema_ok': not missing,
                'error': None,
            })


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

SESSION = 'smoke'


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CIVICFLOW generated workflow client")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--timeout", type=float, default=TIMEOUT)
    args = parser.parse_args()
    result = run(base_url=args.base_url, timeout=args.timeout)
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["status"] == "success" else 1)
