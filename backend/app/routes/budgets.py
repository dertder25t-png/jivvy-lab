"""Compute budget API: view, change (bounded) and boost."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..services import budgets as bg
from ..services.watchdog import record_watchdog_event

router = APIRouter()


class BudgetsReq(BaseModel):
    colab_cu_per_day: float | None = None
    colab_max_session_h: float | None = None
    colab_cycle_cu: float | None = None
    colab_cycle_reset_day: int | None = None
    auto_agent_turns_per_day: int | None = None
    untracked_job_max_h: float | None = None
    boost_pct: float | None = None
    reason: str = ""


class BoostReq(BaseModel):
    kind: str
    evidence: str = ""
    ref: str = ""
    approval_id: int | None = None


@router.get("/api/budgets")
def get_budgets() -> dict[str, Any]:
    bg.colab_usage(max_age=60)  # refresh real usage if snapshot is >60 s old (30 s CLI timeout)
    summ = bg.summary()
    return {"settings": bg.get_settings(), "bounds": bg.HARD_BOUNDS, "today": summ,
            "colab": summ["colab"], "ledger": bg.recent_ledger(30)}


@router.post("/api/budgets")
def set_budgets(req: BudgetsReq) -> dict[str, Any]:
    reason = (req.reason or "").strip()
    if not reason:
        raise HTTPException(status_code=422, detail="reason is required")
    given = {k: v for k, v in req.model_dump(exclude_unset=True).items() if k != "reason"}
    if not given:
        raise HTTPException(status_code=422, detail="give at least one of: " + ", ".join(bg.DEFAULTS))
    old = bg.get_settings()
    new = {**old, **given}
    if "auto_agent_turns_per_day" in given and float(new["auto_agent_turns_per_day"]).is_integer():
        new["auto_agent_turns_per_day"] = int(new["auto_agent_turns_per_day"])
    err = bg.validate(new)
    if err:
        raise HTTPException(status_code=422, detail=err)
    bg.save_settings(new)
    changes = "; ".join(f"{k} {old[k]} -> {new[k]}" for k in given if old[k] != new[k]) or "no change"
    record_watchdog_event("info", "budget_changed", f"{changes}; {reason[:200]}", "updated")
    return {"settings": bg.get_settings(), "today": bg.summary()}


@router.post("/api/budgets/boost")
def boost_budget(req: BoostReq) -> dict[str, Any]:
    r = bg.boost(req.kind, req.evidence, req.ref, approval_id=req.approval_id)
    if not r.get("ok"):
        raise HTTPException(status_code=409 if r.get("needs_approval") else 422,
                            detail={"error": r["error"], "needs_approval": bool(r.get("needs_approval"))})
    return r


class ColabStartReq(BaseModel):
    purpose: str
    max_hours: float
    est_cu: float
    session: str = ""
    dry_run: bool = False


class ColabStopReq(BaseModel):
    session: str = ""
    all: bool = False


@router.post("/api/budgets/colab/start")
def colab_start(req: ColabStartReq) -> dict[str, Any]:
    """Gate + record a Colab start (called by `labctl colab new/run` before launching)."""
    import time

    s = bg.get_settings()
    if len((req.purpose or "").strip()) < 20:
        raise HTTPException(status_code=422, detail="purpose must be >= 20 chars (what + expected result)")
    if not (0 < req.max_hours <= float(s["colab_max_session_h"])):
        raise HTTPException(status_code=422, detail=f"max_hours must be > 0 and <= {s['colab_max_session_h']:g}")
    if req.est_cu < 0:
        raise HTTPException(status_code=422, detail="est_cu must be >= 0")
    bg.colab_usage()
    chk = bg.check("colab", req.est_cu)
    if not chk["allowed"]:
        raise HTTPException(status_code=409, detail=(
            f"{chk['reason']} (remaining {chk['remaining']:g} CU). Shrink the job, wait for tomorrow, "
            "or `labctl budget boost colab --evidence ... --ref exp#N`."))
    if req.dry_run:
        return {"ok": True, **chk}
    bg.record("colab", req.est_cu, req.purpose.strip(), req.session)
    if req.session:
        meta = bg.colab_meta()
        meta[req.session] = {"started": time.time(), "deadline": time.time() + req.max_hours * 3600,
                             "max_h": req.max_hours, "purpose": req.purpose.strip()[:200], "est_cu": req.est_cu}
        bg.set_colab_meta(meta)
    return {"ok": True, **chk}


@router.post("/api/budgets/colab/stop")
def colab_stop(req: ColabStopReq) -> dict[str, Any]:
    meta = bg.colab_meta()
    if req.all:
        meta = {}
    else:
        meta.pop(req.session, None)
    bg.set_colab_meta(meta)
    return {"ok": True, "sessions": list(meta)}
