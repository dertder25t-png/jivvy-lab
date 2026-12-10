from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .config import FRONTEND_DIST_DIR
from .db import init_db
from .routes import agents, chat, experiments, system
from .routes.chat import (
    CHAT_JOBS,
    CHAT_JOBS_LOCK,
    PENDING_MANUAL_WATCHERS,
    PENDING_WATCHERS_LOCK,
    _launch_chat_stream_job,
    _on_watcher_triggered,
)
from .services.cli_bridge import invoke_cli_agent_stream, terminate_all_cli_processes
from .services.git_history import get_working_diff
from .services.controller import recover_running_experiments
from .services.keep_awake import cleanup_stale_inhibitors
from .services.watchdog import set_watcher_callback, watchdog_loop


_log = logging.getLogger("jivvy.startup")


def _step(name: str, fn) -> None:
    """Run one startup step; a failure is logged and never blocks the app."""
    try:
        fn()
    except Exception:
        _log.exception("startup step %r failed (continuing)", name)


def _recover_chat_jobs() -> None:
    # Hook: `recover_interrupted_chat_jobs` is added to routes/chat.py by another change.
    # Works whether or not it exists yet.
    try:
        from .routes.chat import recover_interrupted_chat_jobs  # type: ignore[attr-defined]
    except ImportError:
        return
    recover_interrupted_chat_jobs()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _step("init_db", init_db)
    _step("recover_running_experiments", recover_running_experiments)
    _step("recover_interrupted_chat_jobs", _recover_chat_jobs)
    _step("cleanup_stale_inhibitors", cleanup_stale_inhibitors)
    _step("watcher_callback", lambda: set_watcher_callback(_on_watcher_triggered))
    stop_event = asyncio.Event()
    task = None
    try:
        task = asyncio.create_task(watchdog_loop(stop_event))
    except Exception:
        _log.exception("could not start watchdog loop")
    try:
        yield
    finally:
        stop_event.set()
        if task is not None:
            task.cancel()
        # Experiments are meant to outlive a restart; chat agents are not (their jobs live in memory).
        _step("terminate_chat_cli_processes", terminate_all_cli_processes)


app = FastAPI(
    title="Jivvy AI Research Lab",
    version="0.1.0",
    lifespan=lifespan,
    telemetry={"tracing": False, "logs": False, "metering": False},
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(system.router)
app.include_router(experiments.router)
app.include_router(agents.router)
app.include_router(chat.router)

if FRONTEND_DIST_DIR.exists():
    assets_dir = FRONTEND_DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/") or full_path == "ws" or full_path.startswith("ws/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        candidate = FRONTEND_DIST_DIR / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST_DIR / "index.html"))


__all__ = [
    "app",
    "CHAT_JOBS",
    "CHAT_JOBS_LOCK",
    "PENDING_MANUAL_WATCHERS",
    "PENDING_WATCHERS_LOCK",
    "_launch_chat_stream_job",
    "_on_watcher_triggered",
    "invoke_cli_agent_stream",
    "get_working_diff",
]
