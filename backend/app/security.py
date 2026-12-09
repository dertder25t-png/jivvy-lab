"""Request-level security: Host/Origin checks, Cloudflare Access JWT for remote requests, security headers."""
from __future__ import annotations

import asyncio
import json
import os
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import urlsplit

import jwt

LOCAL_HOSTS = {
    "localhost:8420", "127.0.0.1:8420", "localhost", "127.0.0.1", "[::1]:8420", "[::1]",
    # vite dev server proxy (does not rewrite Host)
    "localhost:5173", "127.0.0.1:5173",
}
LOCAL_CLIENTS = {"127.0.0.1", "::1"}
PROXY_HEADERS = (
    b"cf-connecting-ip", b"cf-ray", b"x-forwarded-for", b"forwarded",
    b"cf-access-jwt-assertion", b"x-real-ip", b"cf-visitor", b"x-forwarded-host",
)
STATE_CHANGING = {"POST", "PUT", "PATCH", "DELETE"}
LOCKED_MSG = "Remote access is locked until Cloudflare Access is configured."
CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)
LEEWAY = 60
_JWKS_LIFESPAN = 3600

_clients: dict[str, jwt.PyJWKClient] = {}


def load_config() -> dict[str, Any]:
    cfg: dict[str, Any] = {}
    try:
        from .db import db_session

        with db_session() as conn:
            row = conn.execute("SELECT value_json FROM lab_settings WHERE key='remote_access'").fetchone()
        if row:
            cfg = json.loads(row["value_json"]) or {}
    except Exception:
        cfg = {}
    team = os.environ.get("JIVVY_CF_TEAM") or cfg.get("team_domain") or ""
    team = team.strip().lower().removeprefix("https://").strip("/")
    if team and "." not in team:
        team += ".cloudflareaccess.com"
    emails_env = os.environ.get("JIVVY_ALLOWED_EMAILS")
    emails = [e.strip().lower() for e in emails_env.split(",") if e.strip()] if emails_env else [
        str(e).strip().lower() for e in (cfg.get("allowed_emails") or []) if str(e).strip()
    ]
    return {
        "team_domain": team,
        "aud": (os.environ.get("JIVVY_CF_AUD") or cfg.get("aud") or "").strip(),
        "hostname": (os.environ.get("JIVVY_PUBLIC_HOST") or cfg.get("hostname") or "").strip().lower(),
        "allowed_emails": emails,
    }


def is_configured(cfg: dict[str, Any]) -> bool:
    return bool(cfg["team_domain"] and cfg["aud"] and cfg["hostname"] and cfg["allowed_emails"])


def _signing_key(token: str, team: str) -> Any:
    client = _clients.get(team)
    if client is None:
        client = jwt.PyJWKClient(
            f"https://{team}/cdn-cgi/access/certs", cache_keys=True, lifespan=_JWKS_LIFESPAN, timeout=10
        )
        _clients[team] = client
    return client.get_signing_key_from_jwt(token).key  # refetches on unknown kid


def verify_access_jwt(token: str, cfg: dict[str, Any]) -> bool:
    """True only if the Cloudflare Access JWT is fully valid. Fails closed on any error."""
    try:
        team = cfg["team_domain"]
        key = _signing_key(token, team)
        claims = jwt.decode(
            token, key, algorithms=["RS256"], audience=cfg["aud"], issuer=f"https://{team}",
            leeway=LEEWAY, options={"require": ["exp", "iss", "aud"], "verify_nbf": True},
        )
        email = str(claims.get("email", "")).strip().lower()
        return bool(email) and email in cfg["allowed_emails"]
    except Exception:
        return False


def _headers(scope) -> dict[bytes, bytes]:
    out: dict[bytes, bytes] = {}
    for k, v in scope.get("headers", []):
        out.setdefault(k.lower(), v)
    return out


def _is_local(scope, hdrs: dict[bytes, bytes]) -> bool:
    client = scope.get("client")
    if not client or client[0] not in LOCAL_CLIENTS:
        return False
    return not any(h in hdrs for h in PROXY_HEADERS)


def _token(hdrs: dict[bytes, bytes]) -> str:
    t = hdrs.get(b"cf-access-jwt-assertion", b"").decode("latin-1").strip()
    if t:
        return t
    cookie = hdrs.get(b"cookie", b"").decode("latin-1")
    if cookie:
        try:
            sc = SimpleCookie()
            sc.load(cookie)
            if "CF_Authorization" in sc:
                return sc["CF_Authorization"].value
        except Exception:
            pass
    return ""


def _origin_ok(origin: str, host: str, remote: bool) -> bool:
    try:
        u = urlsplit(origin)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.netloc:
        return False
    if remote and u.scheme != "https":
        return False
    return u.netloc.lower() == host.lower()


class SecurityMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        hdrs = _headers(scope)
        remote = not _is_local(scope, hdrs)
        host = hdrs.get(b"host", b"").decode("latin-1").strip().lower()
        method = scope.get("method", "GET").upper()

        deny: tuple[int, str] | None = None
        if remote:
            cfg = load_config()
            if not is_configured(cfg):
                deny = (403, LOCKED_MSG)
            elif host != cfg["hostname"]:
                deny = (421, "Misdirected request: unexpected Host.")
            else:
                tok = _token(hdrs)
                ok = bool(tok) and await asyncio.to_thread(verify_access_jwt, tok, cfg)
                if not ok:
                    deny = (403, "Forbidden: invalid or missing Cloudflare Access token.")
        elif host not in LOCAL_HOSTS:
            deny = (421, "Misdirected request: unexpected Host.")

        if deny is None:
            origin = hdrs.get(b"origin", b"").decode("latin-1").strip()
            if origin and (scope["type"] == "websocket" or method in STATE_CHANGING):
                if not _origin_ok(origin, host, remote):
                    deny = (403, "Forbidden: cross-origin request.")

        if scope["type"] == "websocket":
            if deny is not None:
                await receive()  # websocket.connect
                await send({"type": "websocket.close", "code": 1008})
                return
            await self.app(scope, receive, send)
            return

        if deny is not None:
            body = deny[1].encode()
            start = {
                "type": "http.response.start", "status": deny[0],
                "headers": self._sec_headers(remote, [(b"content-type", b"text/plain; charset=utf-8"),
                                                       (b"content-length", str(len(body)).encode())]),
            }
            await send(start)
            await send({"type": "http.response.body", "body": body})
            return

        async def send_wrapped(message) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in self._sec_headers(remote, []) if k not in existing]
                message = {**message, "headers": list(message.get("headers", [])) + extra}
            await send(message)

        await self.app(scope, receive, send_wrapped)

    @staticmethod
    def _sec_headers(remote: bool, base: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
        h = list(base) + [
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"same-origin"),
            (b"x-frame-options", b"DENY"),
            (b"content-security-policy", CSP.encode()),
        ]
        if remote:
            h.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))
        return h


def security_status() -> dict[str, Any]:
    cfg = load_config()
    return {
        "remote_access_configured": is_configured(cfg),
        "hostname": cfg["hostname"],
        "team_domain": cfg["team_domain"],
        "allowed_emails": cfg["allowed_emails"],
        "quick_tunnel_disabled": True,
        "cors": "same-origin",
    }
