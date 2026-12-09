from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend.app import security
from backend.app.main import app

LOCAL = ("127.0.0.1", 1234)
HOST = "lab.example.com"
TEAM = "team.cloudflareaccess.com"
AUD = "aud123"
EMAIL = "me@example.com"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("JIVVY_CF_TEAM", "JIVVY_CF_AUD", "JIVVY_PUBLIC_HOST", "JIVVY_ALLOWED_EMAILS"):
        monkeypatch.delenv(k, raising=False)


def local(**kw):
    return TestClient(app, base_url="http://127.0.0.1:8420", client=LOCAL, **kw)


def remote(host=HOST, **kw):
    return TestClient(app, base_url=f"https://{host}", client=("203.0.113.5", 4000), **kw)


def configure(monkeypatch):
    monkeypatch.setenv("JIVVY_CF_TEAM", TEAM)
    monkeypatch.setenv("JIVVY_CF_AUD", AUD)
    monkeypatch.setenv("JIVVY_PUBLIC_HOST", HOST)
    monkeypatch.setenv("JIVVY_ALLOWED_EMAILS", EMAIL)


def test_local_ok_and_headers():
    r = local().get("/api/security/status")
    assert r.status_code == 200
    assert r.json()["cors"] == "same-origin" and r.json()["quick_tunnel_disabled"] is True
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "access-control-allow-origin" not in r.headers


def test_forwarded_local_is_remote_and_locked():
    r = local().get("/api/security/status", headers={"X-Forwarded-For": "1.2.3.4"})
    assert r.status_code == 403 and "locked" in r.text


def test_bad_host_rejected():
    r = local().get("/api/security/status", headers={"Host": "evil.com"})
    assert r.status_code == 421


def test_foreign_origin_post_rejected_and_same_origin_ok():
    c = local()
    assert c.post("/api/portability/cloudflare/quick-tunnel/stop", headers={"Origin": "https://evil.com"}).status_code == 403
    assert c.post("/api/portability/cloudflare/quick-tunnel/stop", headers={"Origin": "http://127.0.0.1:8420"}).status_code == 200
    assert c.post("/api/portability/cloudflare/quick-tunnel/stop").status_code == 200  # no Origin (labctl/curl)


def test_quick_tunnel_start_gone():
    r = local().post("/api/portability/cloudflare/quick-tunnel/start")
    assert r.status_code == 410 and "Quick tunnels are disabled" in r.text


def test_remote_forged_jwt(monkeypatch):
    configure(monkeypatch)
    assert remote().get("/api/security/status").status_code == 403
    r = remote().get("/api/security/status", headers={"Cf-Access-Jwt-Assertion": "a.b.c"})
    assert r.status_code == 403
    assert remote(host="evil.com").get("/api/security/status").status_code == 421


def test_remote_valid_and_invalid(monkeypatch):
    configure(monkeypatch)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(security, "_signing_key", lambda tok, team: key.public_key())
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def tok(k=key, **over):
        now = int(time.time())
        c = {"aud": [AUD], "iss": f"https://{TEAM}", "email": EMAIL, "exp": now + 600, "nbf": now - 5}
        c.update(over)
        return jwt.encode(c, k, algorithm="RS256", headers={"kid": "k1"})

    def get(t, cookie=False):
        c = remote()
        if cookie:
            c.cookies.set("CF_Authorization", t)
            return c.get("/api/security/status")
        return c.get("/api/security/status", headers={"Cf-Access-Jwt-Assertion": t})

    r = get(tok())
    assert r.status_code == 200 and "strict-transport-security" in r.headers
    assert get(tok(), cookie=True).status_code == 200
    assert get(tok(aud=["other"])).status_code == 403
    assert get(tok(exp=int(time.time()) - 3600)).status_code == 403
    assert get(tok(email="x@example.com")).status_code == 403
    assert get(tok(iss="https://evil.cloudflareaccess.com")).status_code == 403


def test_wrong_signature_rejected(monkeypatch):
    configure(monkeypatch)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setattr(security, "_signing_key", lambda tok, team: key.public_key())
    now = int(time.time())
    t = jwt.encode({"aud": [AUD], "iss": f"https://{TEAM}", "email": EMAIL, "exp": now + 600}, other, algorithm="RS256")
    assert remote().get("/api/security/status", headers={"Cf-Access-Jwt-Assertion": t}).status_code == 403
