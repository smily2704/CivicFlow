"""Request/response normalisation: redaction, API filtering, JSON flattening.

Security rules enforced here:
  * authorization / cookie / token headers are redacted before persistence
  * secret-like payload fields are redacted before persistence
  * only the configured local demo origin + path prefix is treated as API traffic
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

SENSITIVE_HEADERS = {
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "x-auth-token",
    "x-csrf-token",
    "x-access-token",
    "x-session-token",
}

SENSITIVE_KEY_RE = re.compile(
    r"(pass(word)?|pwd|secret|token|api[_-]?key|auth|credential|cookie|session[_-]?id|bearer)",
    re.IGNORECASE,
)

REDACTED = "***REDACTED***"

STOPWORDS = {
    "true", "false", "null", "none", "nil", "undefined",
    "get", "post", "put", "patch", "delete", "head", "options",
    "ok", "yes", "no", "success", "failure", "error",
    "pending", "completed", "reserved", "cancelled", "closed", "open",
}

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ].*)?$")
TIME_RE = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-.:]{2,}$")
ID_FIELD_RE = re.compile(r"(^|_)(id|ids|number|no|ref|reference|code|key|token|sid|uuid|guid|case_number|order_id)($|_)", re.IGNORECASE)


def redact_headers(headers: dict[str, Any] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in (headers or {}).items():
        lk = str(k).lower()
        out[lk] = REDACTED if lk in SENSITIVE_HEADERS else str(v)
    return out


def redact_json(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: (REDACTED if SENSITIVE_KEY_RE.search(str(k)) else redact_json(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_json(v) for v in obj]
    return obj


def redact_body(text: str | None) -> str | None:
    if not text:
        return text
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        # Not JSON: strip obvious secret-looking key=value pairs.
        return re.sub(r"(?i)\b(pass(word)?|pwd|secret|token|api[_-]?key)\s*[:=]\s*[^,&\s\"']+",
                      r"\1=" + REDACTED, text)
    redacted = redact_json(parsed)
    # Preserve the original byte-for-byte when nothing needed redaction so that
    # captured request bodies stay faithful for replay / client generation.
    if redacted == parsed:
        return text
    return json.dumps(redacted, ensure_ascii=False)


def is_api_url(url: str, allowed_origin: str, allowed_prefix: str = "/demo-api/") -> bool:
    """Only the configured loopback origin and path prefix is discovered."""
    try:
        parts = urlsplit(url)
    except Exception:
        return False
    origin = urlsplit(allowed_origin)
    if parts.scheme not in ("http", "https") or origin.scheme not in ("http", "https"):
        return False
    if (parts.hostname or "").lower() != (origin.hostname or "").lower():
        return False
    default_port = {"http": 80, "https": 443}
    if (parts.port or default_port[parts.scheme]) != (
        origin.port or default_port[origin.scheme]
    ):
        return False
    return parts.path.startswith(allowed_prefix)


def flatten_json(obj: Any, prefix: str = "$") -> dict[str, Any]:
    """Flatten to {json_path: scalar}. Lists become $.a[0].b, empty -> prefix."""
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        if not obj:
            out[prefix] = {}
        for k, v in obj.items():
            out.update(flatten_json(v, f"{prefix}.{k}"))
    elif isinstance(obj, list):
        if not obj:
            out[prefix] = []
        for i, v in enumerate(obj):
            out.update(flatten_json(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def leaf_name(json_path: str) -> str:
    part = json_path.rsplit(".", 1)[-1]
    part = part.split("[", 1)[0]
    return part


def plausible_request_value(value: str) -> bool:
    """Reject low-information values that would create false dependencies."""
    if not isinstance(value, str):
        value = str(value)
    v = value.strip()
    if len(v) < 4:
        return False
    if v.lower() in STOPWORDS:
        return False
    if DATE_RE.match(v) or TIME_RE.match(v):
        return False
    if v.isdigit():
        return False
    if not IDENTIFIER_RE.match(v):
        return False
    # Require identifier characterisitics: digit/hyphen/underscore variety.
    return bool(re.search(r"[\-_:.]", v) or re.search(r"\d", v))


def is_identifier_field(field: str, value: str) -> bool:
    if ID_FIELD_RE.search(field or ""):
        return plausible_request_value(value)
    return plausible_request_value(value)
