"""ntfy phone-alert settings."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from ..services import notify as svc

router = APIRouter()


class SettingsReq(BaseModel):
    enabled: bool | None = None
    app_url: str | None = None
    regenerate_topic: bool = False


def _out(s: dict[str, Any]) -> dict[str, Any]:
    return {**s, "subscribe_url": f"{s['server'].rstrip('/')}/{s['topic']}"}


@router.get("/api/notify/settings")
def get_settings() -> dict[str, Any]:
    return _out(svc.get_settings())


@router.post("/api/notify/settings")
def post_settings(req: SettingsReq) -> dict[str, Any]:
    return _out(svc.update_settings(req.enabled, req.app_url, req.regenerate_topic,
                                    set_app_url="app_url" in req.model_fields_set))


@router.post("/api/notify/test")
def test() -> dict[str, Any]:
    return {"sent": svc.push("Jivvy Lab test alert", "Phone alerts are working.", tags=["white_check_mark"])}
