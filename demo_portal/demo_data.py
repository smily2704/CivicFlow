"""Synthetic Indian court information portal (demo data + API routes).

IMPORTANT: this is a fully synthetic demonstration application. It does not
connect to any real court system, government service or external network.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/demo-api", tags=["demo"])

SESSION_ID = "SESS-8891"

CASES: dict[str, dict] = {
    "CASE-1042": {
        "case_id": "CASE-1042",
        "case_number": "WP-2026-1042",
        "status": "Pending",
        "court": "High Court Demo Bench",
        "parties": {
            "petitioner": "Example Petitioner",
            "respondent": "Example Department",
        },
        "hearings": [
            {"date": "2026-10-12", "purpose": "Preliminary Hearing", "status": "Completed"},
            {"date": "2026-11-09", "purpose": "Evidence Review", "status": "Scheduled"},
        ],
        "order": {
            "order_id": "ORDER-77",
            "date": "2026-10-12",
            "summary": "Matter listed for further proceedings.",
        },
    },
    "CASE-2077": {
        "case_id": "CASE-2077",
        "case_number": "CIV-2026-2077",
        "status": "Reserved",
        "court": "District Demo Court",
        "parties": {
            "petitioner": "Example Individual",
            "respondent": "Example Municipality",
        },
        "hearings": [
            {"date": "2026-09-03", "purpose": "Filing Hearing", "status": "Completed"},
        ],
        "order": {
            "order_id": "ORDER-58",
            "date": "2026-09-03",
            "summary": "Documents called for; next date fixed.",
        },
    },
    "CASE-3311": {
        "case_id": "CASE-3311",
        "case_number": "WP-2026-3311",
        "status": "Reserved",
        "court": "High Court Demo Bench",
        "parties": {
            "petitioner": "Example Society",
            "respondent": "Example Board",
        },
        "hearings": [
            {"date": "2026-08-21", "purpose": "Notice Hearing", "status": "Completed"},
        ],
        "order": {
            "order_id": "ORDER-91",
            "date": "2026-08-21",
            "summary": "Reply directed to be filed within four weeks.",
        },
    },
}


class NoteIn(BaseModel):
    case_id: str
    order_id: str
    note: str = Field(min_length=1, max_length=500)
    author: str = Field(min_length=1, max_length=100)


def _require_sid(sid: str) -> str:
    if sid != SESSION_ID:
        raise HTTPException(status_code=401, detail="missing or invalid sid")
    return sid


@router.post("/session")
def start_session() -> dict:
    """Issue the synthetic session identifier used by every later request."""
    return {
        "session_id": SESSION_ID,
        "issued_at": "2026-12-01T00:00:00Z",
        "synthetic": True,
        "note": "Synthetic session for the CIVICFLOW demonstration portal.",
    }


@router.get("/cases/search")
def search_cases(case_number: str = "", sid: str = "") -> dict:
    _require_sid(sid)
    needle = case_number.strip().lower()
    results = [
        {"case_id": c["case_id"], "case_number": c["case_number"], "court": c["court"]}
        for c in CASES.values()
        if not needle or needle in c["case_number"].lower()
    ]
    return {"results": results, "count": len(results)}


@router.get("/cases/{case_id}")
def case_details(case_id: str, sid: str = "") -> dict:
    _require_sid(sid)
    case = CASES.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    return {
        "case_id": case["case_id"],
        "case_number": case["case_number"],
        "status": case["status"],
        "court": case["court"],
        "parties": case["parties"],
    }


@router.get("/cases/{case_id}/history")
def case_history(case_id: str, sid: str = "") -> dict:
    _require_sid(sid)
    case = CASES.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    return {"case_id": case["case_id"], "hearings": case["hearings"]}


@router.get("/cases/{case_id}/orders/latest")
def latest_order(case_id: str, sid: str = "") -> dict:
    _require_sid(sid)
    case = CASES.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    order = case["order"]
    return {
        "case_id": case["case_id"],
        "order_id": order["order_id"],
        "date": order["date"],
        "summary": order["summary"],
    }


@router.post("/cases/{case_id}/notes")
def file_note(case_id: str, payload: NoteIn, sid: str = "") -> dict:
    _require_sid(sid)
    case = CASES.get(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="case not found")
    if payload.case_id != case_id:
        raise HTTPException(status_code=409, detail="payload case_id does not match path")
    if payload.order_id != case["order"]["order_id"]:
        raise HTTPException(status_code=409, detail="payload order_id does not match latest order")
    return {
        "note_id": "NOTE-1",
        "case_id": case_id,
        "order_id": payload.order_id,
        "author": payload.author,
        "saved": True,
    }
