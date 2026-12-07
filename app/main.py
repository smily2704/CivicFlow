"""CIVICFLOW FastAPI application entry point."""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import config, database
from app.routes.api import router
from demo_portal.demo_data import router as demo_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    database.init_db()
    yield


app = FastAPI(
    title="CIVICFLOW",
    version=config.APP_VERSION,
    description=(
        "Evidence-guided reconstruction of stateful API workflows from observed "
        "browser traffic, with HTTPX client generation, schema drift analysis "
        "and workflow replay."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:8001",
        "http://localhost:8001",
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(demo_router)

app.mount("/static", StaticFiles(directory=str(config.frontend_dir())), name="static")
app.mount("/demo", StaticFiles(directory=str(config.demo_dir())), name="demo")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(str(config.frontend_dir() / "index.html"))


@app.get("/portal", include_in_schema=False)
def portal() -> FileResponse:
    return FileResponse(str(config.demo_dir() / "portal.html"))
