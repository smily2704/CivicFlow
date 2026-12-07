"""Fetch/XHR traffic collection with request/response pairing and redaction."""
from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from collections import deque
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from app.capture.normalizer import is_api_url, redact_body, redact_headers
from app.models.schemas import Trace

STATIC_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".css", ".js", ".mjs",
    ".woff", ".woff2", ".ttf", ".eot", ".map", ".webp", ".mp4", ".mp3",
)


async def _resolve(value: Any) -> Any:
    if inspect.isawaitable(value):
        return await value
    return value


class NetworkCollector:
    """Pairs requests with responses using a FIFO queue keyed by (method, url)."""

    def __init__(self, allowed_origin: str, allowed_prefix: str = "/demo-api/", session: str = ""):
        self.allowed_origin = allowed_origin
        self.allowed_prefix = allowed_prefix
        self.session = session
        self.pending: dict[tuple[str, str], deque[dict[str, Any]]] = {}
        self.traces: list[Trace] = []
        self.tasks: list[asyncio.Future] = []
        self.dropped = 0

    # ------------------------- request side ------------------------------ #
    def on_request(self, request: Any) -> None:
        try:
            resource_type = getattr(request, "resource_type", "") or ""
            url = request.url
            method = (request.method or "GET").upper()
            if resource_type not in ("xhr", "fetch"):
                self.dropped += 1
                return
            if urlsplit(url).path.lower().endswith(STATIC_EXTENSIONS):
                self.dropped += 1
                return
            if not is_api_url(url, self.allowed_origin, self.allowed_prefix):
                self.dropped += 1
                return
            headers = redact_headers(getattr(request, "headers", {}) or {})
            try:
                post_data = request.post_data
            except Exception:
                post_data = None
            parts = urlsplit(url)
            rec = {
                "id": "tr_" + uuid.uuid4().hex[:12],
                "method": method,
                "url": url,
                "path": parts.path,
                "query": dict(parse_qsl(parts.query, keep_blank_values=True)),
                "headers": headers,
                "request_body": redact_body(post_data) if post_data else None,
                "request_content_type": headers.get("content-type"),
                "started_at": time.time(),
                "resource_type": resource_type,
            }
            self.pending.setdefault((method, url), deque()).append(rec)
        except Exception:
            self.dropped += 1

    # ------------------------- response side ----------------------------- #
    def on_response(self, response: Any) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            self.tasks.append(loop.create_task(self._handle_response(response)))
        else:  # synchronous contexts (unit tests)
            asyncio.run(self._handle_response(response))

    async def drain(self) -> None:
        if self.tasks:
            await asyncio.gather(*self.tasks, return_exceptions=True)
            self.tasks = []

    async def _handle_response(self, response: Any) -> None:
        try:
            request = response.request
            key = ((request.method or "GET").upper(), request.url)
            queue = self.pending.get(key)
            if not queue:
                return
            rec = queue.popleft()
            try:
                text = await _resolve(response.text())
            except Exception:
                text = None
            headers = redact_headers(getattr(response, "headers", {}) or {})
            finished = time.time()
            trace = Trace(
                id=rec["id"],
                session=self.session,
                seq=0,
                method=rec["method"],
                url=rec["url"],
                path=rec["path"],
                query=rec["query"],
                headers=rec["headers"],
                request_body=rec["request_body"],
                request_content_type=rec["request_content_type"],
                status=getattr(response, "status", None),
                response_content_type=headers.get("content-type"),
                response_body=text,
                started_at=rec["started_at"],
                finished_at=finished,
                duration_ms=round((finished - rec["started_at"]) * 1000, 2),
                resource_type=rec["resource_type"],
            )
            self.traces.append(trace)
        except Exception:
            self.dropped += 1

    # ---------------------------- output --------------------------------- #
    def finish(self) -> list[Trace]:
        self.traces.sort(key=lambda t: (t.started_at, t.method, t.url))
        for i, t in enumerate(self.traces, start=1):
            t.seq = i
        return list(self.traces)
