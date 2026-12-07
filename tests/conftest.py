"""Shared pytest fixtures: one live server, one full capture->replay pipeline."""
from __future__ import annotations

import os
import pathlib
import socket
import sys
import tempfile
import threading
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="civicflow_tests_")
os.environ["CIVICFLOW_DB"] = os.path.join(_TMP, "civicflow.db")


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="session")
def live_server():
    """Run the real FastAPI app (demo portal + API) on a free loopback port."""
    import httpx
    import uvicorn

    from app.main import app

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    for _ in range(150):
        try:
            if httpx.get(base_url + "/api/health", timeout=1.0).status_code == 200:
                break
        except Exception:
            pass
        time.sleep(0.1)
    else:
        raise RuntimeError("uvicorn test server failed to start")

    yield base_url

    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="session")
def pipeline(live_server):
    """Full vertical slice executed once: browser capture -> inference ->
    workflow graph -> client generation -> replay. Returns every stage."""
    import httpx

    client = httpx.Client(base_url=live_server, timeout=180)
    try:
        discover = client.post("/api/discover", json={"base_url": live_server, "headless": True})
        assert discover.status_code == 200, discover.text
        d = discover.json()
        session = d["session"]

        workflow = client.get("/api/workflow", params={"session": session})
        assert workflow.status_code == 200, workflow.text

        generated = client.post("/api/generate-client", json={"session": session})
        assert generated.status_code == 200, generated.text

        replay = client.post("/api/replay", json={"session": session, "base_url": live_server})
        assert replay.status_code == 200, replay.text

        yield {
            "base_url": live_server,
            "session": session,
            "discover": d,
            "workflow": workflow.json(),
            "client": generated.json(),
            "replay": replay.json(),
            "http": client,
        }
    finally:
        client.close()
