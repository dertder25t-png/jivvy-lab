"""Pending approvals that can be answered from the laptop dialog or the web app."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..services import approvals as svc

router = APIRouter()

_PROXY_HEADERS = ("cf-connecting-ip", "x-forwarded-for", "forwarded")


class CreateReq(BaseModel):
    kind: str = "approve"
    summary: str
    detail: str = ""
    command: str = ""
    timeout_s: int = Field(600, ge=30, le=3600)


class DecideReq(BaseModel):
    decision: Literal["approve", "deny"]
    via: Literal["app", "desktop"] = "app"
    pin: str | None = None


@router.post("/api/approvals")
def create(req: CreateReq) -> dict[str, Any]:
    return svc.create_approval(req.kind, req.summary, req.detail, req.command, req.timeout_s)


@router.get("/api/approvals")
def list_(status: Literal["pending", "all"] = "pending") -> list[dict[str, Any]]:
    return svc.list_approvals(status, 50)


@router.get("/api/approvals/pin")
def pin_status() -> dict[str, Any]:
    return svc.pin_state()


@router.get("/api/approvals/{aid}")
def get_one(aid: int) -> dict[str, Any]:
    r = svc.get_approval(aid)
    if not r:
        raise HTTPException(404, "Approval not found")
    return r


@router.post("/api/approvals/{aid}/decide")
def decide(aid: int, req: DecideReq, request: Request) -> dict[str, Any]:
    host = request.client.host if request.client else ""
    is_local = host in ("127.0.0.1", "::1") and not any(h in request.headers for h in _PROXY_HEADERS)
    try:
        return svc.decide_approval(aid, req.decision, req.via, req.pin, is_local)
    except svc.DecideError as e:
        raise HTTPException(e.code, e.detail)
