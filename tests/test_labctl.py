from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import labctl  # noqa: E402

from backend.app.db import db_session  # noqa: E402
from backend.app.main import app  # noqa: E402


def mem(client, title, category="discovery", **kw):
    body = {"category": category, "title": title, "summary": kw.pop("summary", "s"), **kw}
    return client.post("/api/memory", json=body).json()


def test_memory_dedupe_caps_search_limit_prune() -> None:
    with TestClient(app) as c:
        a = mem(c, "Dup title", summary="one")
        b = mem(c, "dup TITLE", summary="two")
        assert a["id"] == b["id"] and b["summary"] == "two" and b["deduped"] is True
        assert mem(c, "Dup title", category="idea")["id"] != a["id"]

        big = mem(c, "T" * 500, summary="x" * 5000)
        assert len(big["title"]) <= 200 and len(big["summary"]) <= 1500

        for i in range(8):
            mem(c, f"bulk {i}", tags=["pinned"] if i == 0 else [])
        assert len(c.get("/api/memory?q=bulk").json()) == 8
        assert len(c.get("/api/memory?q=bulk&limit=3").json()) == 3
        assert len(c.get("/api/memory?limit=100000").json()) <= 200

        with db_session() as conn:
            total = conn.execute("SELECT COUNT(*) FROM research_memory WHERE status='active'").fetchone()[0]
        res = c.post("/api/memory/prune?max_active=%d" % (total - 3)).json()
        assert res["archived"] == 3 and res["active_remaining"] == total - 3
        rows = c.get("/api/memory?limit=200").json()
        assert [r for r in rows if r["title"] == "bulk 0"][0]["status"] == "active"  # pinned survives
        assert sum(r["status"] == "archived" for r in rows) == 3

        up = c.patch(f"/api/memory/{a['id']}", json={"title": "Renamed", "tags": ["x"]}).json()
        assert up["title"] == "Renamed"


def run_cli(monkeypatch, client, argv):
    def fake_api(method, path, body=None, params=None):
        r = client.request(method, path, json=body, params={k: v for k, v in (params or {}).items() if v is not None})
        if r.status_code >= 400:
            raise labctl.LabError(f"HTTP {r.status_code}: {r.text}")
        return r.json()

    monkeypatch.setattr(labctl, "api", fake_api)
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = labctl.main(argv)
    return rc, out.getvalue(), err.getvalue()


def test_cli_commands(monkeypatch) -> None:
    with TestClient(app) as c:
        rc, out, _ = run_cli(monkeypatch, c, ["status"])
        assert rc == 0 and "health=ok" in out
        rc, out, _ = run_cli(monkeypatch, c, ["health", "--json"])
        assert json.loads(out)["status"] == "ok"
        rc, out, _ = run_cli(monkeypatch, c, ["exp", "create", "--title", "CLI exp", "--args", "--iterations", "5"])
        assert rc == 0 and "created" in out
        eid = c.get("/api/experiments").json()[0]["id"]
        assert run_cli(monkeypatch, c, ["exp", "show", str(eid)])[0] == 0
        assert run_cli(monkeypatch, c, ["exp", "note", str(eid), "a", "note"])[0] == 0
        assert run_cli(monkeypatch, c, ["exp", "logs", str(eid)])[0] == 0
        rc, out, _ = run_cli(monkeypatch, c, ["watch", "add", "--name", "w", "--prompt", "p", "--interval", "30"])
        assert rc == 0
        wid = c.get("/api/watchers").json()[0]["id"]
        assert run_cli(monkeypatch, c, ["watch", "list"])[0] == 0
        assert run_cli(monkeypatch, c, ["watch", "rm", str(wid)])[0] == 0
        assert run_cli(monkeypatch, c, ["alerts"])[0] == 0
        rc, out, _ = run_cli(monkeypatch, c, ["memory", "add", "--category", "idea", "--title", "cli mem", "--summary", "x"])
        assert rc == 0 and "added" in out
        rc, out, _ = run_cli(monkeypatch, c, ["memory", "search", "cli mem"])
        assert "cli mem" in out
        mid = c.get("/api/memory?q=cli mem").json()[0]["id"]
        assert run_cli(monkeypatch, c, ["memory", "update", str(mid), "--status", "archived"])[0] == 0
        assert run_cli(monkeypatch, c, ["memory", "rm", str(mid)])[0] == 0
        assert run_cli(monkeypatch, c, ["telemetry"])[0] == 0
        assert run_cli(monkeypatch, c, ["wait", "exp", str(eid), "--until", "done", "--max", "1", "--poll", "0.2"])[0] == 3


def test_cli_api_down_exits_nonzero(monkeypatch, capsys) -> None:
    monkeypatch.setattr(labctl, "BASE", "http://127.0.0.1:1")
    assert labctl.main(["status"]) == 1
    assert "unreachable" in capsys.readouterr().err


def test_wait_cap() -> None:
    assert labctl.WAIT_HARD_MAX == 240 and labctl.TIMEOUT <= 30
