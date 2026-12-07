"""CIVICFLOW configuration. Everything is read from environment variables."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlsplit

try:
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - dotenv is optional at runtime
    pass

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent

APP_NAME = "CIVICFLOW"
APP_VERSION = "0.1.0"

# Only loopback hosts may be targeted by the browser capture / replay engine.
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def db_path() -> Path:
    raw = os.getenv("CIVICFLOW_DB", str(ROOT_DIR / "data" / "civicflow.db"))
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT_DIR / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def default_base_url() -> str:
    return os.getenv("CIVICFLOW_BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def allowed_path_prefix() -> str:
    """Discovery is restricted to this path prefix on the configured origin."""
    return os.getenv("CIVICFLOW_ALLOWED_PREFIX", "/demo-api/")


def headless_default() -> bool:
    return os.getenv("CIVICFLOW_HEADLESS", "true").lower() in ("1", "true", "yes")


def is_loopback_url(url: str) -> bool:
    """Reject arbitrary navigation / SSRF style targets."""
    try:
        parts = urlsplit(url)
    except Exception:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    return (parts.hostname or "").lower() in LOOPBACK_HOSTS


def frontend_dir() -> Path:
    return ROOT_DIR / "frontend"


def demo_dir() -> Path:
    return ROOT_DIR / "demo_portal"


def generated_dir() -> Path:
    d = ROOT_DIR / "generated_clients"
    d.mkdir(parents=True, exist_ok=True)
    return d


def evaluation_dir() -> Path:
    return ROOT_DIR / "evaluation"
