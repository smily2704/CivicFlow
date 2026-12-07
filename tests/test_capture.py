"""Capture tests: pairing, redaction, filtering and real browser traffic."""
from __future__ import annotations

import json

import httpx

from app.capture.network_capture import NetworkCollector
from app.capture.normalizer import is_api_url, redact_body, redact_headers

ORIGIN = "http://127.0.0.1:8000"


class FakeRequest:
    def __init__(self, method="GET", url=ORIGIN + "/demo-api/x", resource_type="xhr",
                 headers=None, post_data=None):
        self.method = method
        self.url = url
        self.resource_type = resource_type
        self.headers = headers or {}
        self.post_data = post_data


class FakeResponse:
    def __init__(self, request, status=200, headers=None, text="{}"):
        self.request = request
        self.status = status
        self.headers = headers or {"content-type": "application/json"}
        self._text = text

    def text(self):
        return self._text


def test_api_url_filtering():
    assert is_api_url(ORIGIN + "/demo-api/cases/search", ORIGIN)
    assert not is_api_url("http://evil.example/demo-api/x", ORIGIN)
    assert not is_api_url(ORIGIN + "/static/app.js", ORIGIN)
    assert not is_api_url("http://127.0.0.1:9999/demo-api/x", ORIGIN)


def test_static_assets_and_documents_are_not_captured():
    c = NetworkCollector(allowed_origin=ORIGIN)
    c.on_request(FakeRequest(url=ORIGIN + "/demo-api/logo.png", resource_type="image"))
    c.on_request(FakeRequest(url=ORIGIN + "/static/app.css", resource_type="stylesheet"))
    c.on_request(FakeRequest(url=ORIGIN + "/demo/portal.html", resource_type="document"))
    c.on_request(FakeRequest(url="http://127.0.0.1:8000/other-api/x", resource_type="fetch"))
    assert c.finish() == []
    assert c.dropped == 4


def test_request_response_pairing():
    c = NetworkCollector(allowed_origin=ORIGIN)
    r1 = FakeRequest(url=ORIGIN + "/demo-api/a")
    r2 = FakeRequest(method="POST", url=ORIGIN + "/demo-api/a", post_data='{"x":1}')
    c.on_request(r1)
    c.on_request(r2)
    # Responses arrive in reverse order: FIFO is per (method, url), so pairing holds.
    c.on_response(FakeResponse(r2, status=201, text='{"ok":true}'))
    c.on_response(FakeResponse(r1, status=200, text='{"value":"V-1"}'))
    traces = c.finish()
    assert len(traces) == 2
    by_method = {t.method: t for t in traces}
    assert by_method["GET"].status == 200
    assert json.loads(by_method["GET"].response_body) == {"value": "V-1"}
    assert by_method["POST"].status == 201
    assert by_method["POST"].request_body == '{"x":1}'
    assert [t.seq for t in traces] == [1, 2]


def test_sensitive_headers_are_redacted():
    out = redact_headers({
        "Authorization": "Bearer super-secret-value",
        "Cookie": "session=abc",
        "X-Api-Key": "k-123",
        "Accept": "application/json",
    })
    assert out["authorization"] == "***REDACTED***"
    assert out["cookie"] == "***REDACTED***"
    assert out["x-api-key"] == "***REDACTED***"
    assert out["accept"] == "application/json"
    assert "super-secret-value" not in json.dumps(out)


def test_sensitive_payload_fields_are_redacted():
    body = json.dumps({"username": "u", "password": "hunter2", "token": "abc123", "nested": {"api_key": "k"}})
    redacted = redact_body(body)
    assert "hunter2" not in redacted
    assert "abc123" not in redacted
    assert '"***REDACTED***"' in redacted
    parsed = json.loads(redacted)
    assert parsed["username"] == "u"


def test_collector_persists_only_redacted_data():
    c = NetworkCollector(allowed_origin=ORIGIN)
    req = FakeRequest(
        method="POST",
        url=ORIGIN + "/demo-api/login",
        headers={"Authorization": "Bearer topsecret", "Content-Type": "application/json"},
        post_data='{"user":"a","password":"topsecret"}',
    )
    c.on_request(req)
    c.on_response(FakeResponse(req, text='{"ok":true}'))
    traces = c.finish()
    assert len(traces) == 1
    blob = json.dumps(traces[0].model_dump())
    assert "topsecret" not in blob
    assert traces[0].headers["authorization"] == "***REDACTED***"


def test_paired_traces_from_live_capture_are_complete(pipeline):
    """Real browser capture: 6 paired request/response records with JSON bodies."""
    base_url = pipeline["base_url"]
    r = httpx.get(f"{base_url}/api/traces", params={"session": pipeline["session"]}, timeout=30)
    assert r.status_code == 200
    payload = r.json()
    traces = payload["traces"]
    assert payload["count"] == 6

    for t in traces:
        assert t["status"] == 200, t["path"]
        assert t["response_body"], "response body must be captured"
        json.loads(t["response_body"])  # JSON extraction works
        assert t["duration_ms"] >= 0
        assert t["started_at"] <= t["finished_at"]
        assert t["seq"] >= 1

    methods = [t["method"] for t in traces]
    assert methods.count("POST") == 2
    assert methods.count("GET") == 4

    # Session state and identifiers travel through the captured requests.
    assert traces[0]["path"] == "/demo-api/session"
    assert any("CASE-1042" in t["path"] for t in traces)
    # No secrets persisted.
    blob = json.dumps(traces)
    assert "authorization" not in blob.lower().replace('"authorization"', "")
