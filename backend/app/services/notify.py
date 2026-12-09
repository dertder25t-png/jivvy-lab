"""Push alerts to the phone via ntfy (https://ntfy.sh).

Settings live in lab_settings key 'ntfy'. Messages travel through a third-party server,
so callers must pass short, generic text only.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
import urllib.request
from typing import Any

from ..db import db_session

_log = logging.getLogger(__name__)
KEY = "ntfy"
PRIORITIES = {"min", "low", "default", "high", "urgent"}
MAX_PER_HOUR = 30

_lock = threading.Lock()
_dedupe: dict[str, float] = {}
_sent: list[float] = []


def _defaults() -> dict[str, Any]:
    return {"server": "https://ntfy.sh", "topic": "jivvy-" + secrets.token_hex(16), "enabled": False, "app_url": None}


def get_settings() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT value_json FROM lab_settings WHERE key=?", (KEY,)).fetchone()
        cur: dict[str, Any] = {}
        if row:
            try:
                cur = json.loads(row["value_json"]) or {}
            except ValueError:
                cur = {}
        full = {**_defaults(), **{k: v for k, v in cur.items() if k in ("server", "topic", "enabled", "app_url")}}
        if not cur.get("topic") or full != cur:
            _save(conn, full)
    return full


def _save(conn, value: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO lab_settings (key, value_json) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
        (KEY, json.dumps(value)),
    )


def update_settings(enabled: bool | None = None, app_url: str | None = None,
                    regenerate_topic: bool = False, set_app_url: bool = False) -> dict[str, Any]:
    cur = get_settings()
    if enabled is not None:
        cur["enabled"] = bool(enabled)
    if set_app_url:
        cur["app_url"] = (app_url or "").strip()[:300] or None
    if regenerate_topic:
        cur["topic"] = "jivvy-" + secrets.token_hex(16)
    with db_session() as conn:
        _save(conn, cur)
    return cur


def _ascii(s: str) -> str:
    return s.encode("ascii", "replace").decode("ascii").replace("\n", " ").replace("\r", " ")


def _send(settings: dict[str, Any], title: str, message: str, priority: str,
          tags: list[str] | None, click: str | None) -> bool:
    try:
        url = settings["server"].rstrip("/") + "/" + settings["topic"]
        headers = {"Title": _ascii(title)[:100], "Priority": priority}
        if tags:
            headers["Tags"] = ",".join(_ascii(t) for t in tags)
        if not click and settings.get("app_url"):
            click = settings["app_url"].rstrip("/") + "#approvals"
        if click:
            headers["Click"] = click
        req = urllib.request.Request(url, data=message.encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp.read()
        return True
    except Exception as e:  # never raise
        _log.warning("ntfy push failed: %s", type(e).__name__)
        return False


def push(title: str, message: str, priority: str = "default", tags: list[str] | None = None,
         click: str | None = None, dedupe_key: str | None = None, dedupe_s: int = 300,
         _sync: bool = False) -> bool:
    """Send a phone alert via ntfy. Non-blocking (daemon thread), never raises.

    PRIVACY: the message goes through a third-party server (ntfy.sh). Callers must pass
    short generic text only: never commands, file paths, summaries or secrets. The
    message is truncated to 200 characters. Returns True if the push was queued.
    """
    try:
        settings = get_settings()
        if not settings.get("enabled"):
            return False
        if priority not in PRIORITIES:
            priority = "default"
        now = time.monotonic()
        with _lock:
            if dedupe_key:
                last = _dedupe.get(dedupe_key)
                if last is not None and now - last < dedupe_s:
                    return False
            _sent[:] = [t for t in _sent if now - t < 3600]
            if len(_sent) >= MAX_PER_HOUR:
                _log.warning("ntfy rate limit hit; dropping push")
                return False
            _sent.append(now)
            if dedupe_key:
                _dedupe[dedupe_key] = now
        msg = str(message)[:200]
        if _sync:
            return _send(settings, str(title), msg, priority, tags, click)
        threading.Thread(target=_send, args=(settings, str(title), msg, priority, tags, click),
                         daemon=True).start()
        return True
    except Exception:
        _log.warning("ntfy push error", exc_info=True)
        return False
