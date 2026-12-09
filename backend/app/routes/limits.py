"""Agent-adjustable memory/swap limits. Hard bounds live in services/memory_limits.py and are not editable."""
from __future__ import annotations

import asyncio
import json
import subprocess
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..db import db_session
from ..services import memory_limits as ml
from ..services.watchdog import record_watchdog_event

router = APIRouter()


class MemoryLimitsReq(BaseModel):
    memory_high_gb: float | None = None
    memory_max_gb: float | None = None
    memory_swap_max_gb: float | None = None
    memguard_warn_gb: float | None = None
    memguard_kill_gb: float | None = None
    psi_full_kill: float | None = None
    reason: str = ""


class SwapReq(BaseModel):
    size_gb: int
    reason: str = ""


@router.get("/api/limits/memory")
def get_memory_limits() -> dict[str, Any]:
    return ml.full_state()


@router.post("/api/limits/memory")
def set_memory_limits(req: MemoryLimitsReq) -> dict[str, Any]:
    reason = (req.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="reason is required")
    given = {f: getattr(req, f) for f in ml.FIELDS if getattr(req, f) is not None}
    if not given:
        raise HTTPException(status_code=422, detail="give at least one of: " + ", ".join(ml.FIELDS))
    old = ml.get_settings()
    new = {**old, **{k: float(v) for k, v in given.items()}}
    err = ml.validate(new)
    if err:
        raise HTTPException(status_code=422, detail=err)
    try:
        ml.apply_cgroup(new)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"systemctl failed, nothing saved: {exc}")
    with db_session() as conn:
        conn.execute("INSERT OR REPLACE INTO lab_settings (key, value_json) VALUES (?, ?)", (ml.SETTING_KEY, json.dumps(new)))
    ml.invalidate_cache()
    changes = "; ".join(f"{k} {old[k]:g} -> {new[k]:g}" for k in given if old[k] != new[k]) or "no change"
    record_watchdog_event("info", "memory_limits_changed", f"{changes}; {reason[:200]}", "updated")
    return ml.full_state()


@router.post("/api/limits/swap")
async def set_swap(req: SwapReq) -> dict[str, Any]:
    reason = (req.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="reason is required")
    if not (2 <= req.size_gb <= 32):
        raise HTTPException(status_code=422, detail="size_gb must be between 2 and 32")
    if not ml.helper_installed():
        raise HTTPException(status_code=503, detail="swap helper is not installed. A human must run: sudo bash deploy/install_swapctl.sh")
    before = ml.swap_info(True)["total_gb"]
    try:
        r = await asyncio.to_thread(
            subprocess.run, ["sudo", "-n", ml.HELPER, "set-size", str(req.size_gb)],
            capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=400, detail="swap helper timed out after 600 s")
    if r.returncode != 0:
        raise HTTPException(status_code=400, detail=(r.stderr or r.stdout or f"helper exited {r.returncode}").strip())
    record_watchdog_event("info", "swap_changed", f"swap total {before:g} GB -> set to {req.size_gb} GB; {reason[:200]}", "updated")
    return ml.full_state()
