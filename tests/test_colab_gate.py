from __future__ import annotations

import sys
from argparse import Namespace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import labctl  # noqa: E402

from backend.app.services import budgets as bg  # noqa: E402


def test_sub_detection_fails_closed() -> None:
    assert labctl._colab_sub(["new", "--gpu", "T4"]) == ("new", 0)
    assert labctl._colab_sub(["--logtostderr", "run", "x.py"]) == ("run", 1)
    for bad in (["-c", "cfg", "new", "--gpu", "T4"], ["--auth", "oauth2", "run", "--gpu=T4", "x.py"],
                ["--gpu", "T4"]):
        with pytest.raises(labctl.LabError):
            labctl._colab_sub(bad)


def test_cmd_colab_refuses_hidden_subcommand_without_running(monkeypatch) -> None:
    calls = []
    monkeypatch.setattr(labctl, "_colab_bin", lambda: "/fake/colab")
    monkeypatch.setattr(labctl.subprocess, "call", lambda *a, **k: calls.append(a) or 0)
    monkeypatch.setattr(labctl.subprocess, "run", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(labctl, "api", lambda *a, **k: calls.append(a) or {})
    with pytest.raises(labctl.LabError):
        labctl.cmd_colab(Namespace(args=["-c", "cfg", "new", "--gpu", "T4"]))
    assert calls == []


def test_new_gets_generated_session_name_and_stop_keeps_meta_on_failure(monkeypatch) -> None:
    api_calls, proc = [], []
    monkeypatch.setattr(labctl, "_colab_bin", lambda: "/fake/colab")
    monkeypatch.setattr(labctl, "api", lambda m, p, b=None, **k: api_calls.append((p, b)) or {})
    monkeypatch.setattr(labctl, "ask_approval", lambda *a, **k: 0)
    monkeypatch.setattr(labctl.subprocess, "run", lambda *a, **k: Namespace(stdout="bal", stderr=""))
    monkeypatch.setattr(labctl.subprocess, "call", lambda cmd, **k: proc.append(cmd) or 0)
    labctl.cmd_colab(Namespace(args=["new", "--gpu", "T4", "--purpose", "x" * 25, "--max-hours", "1", "--est-cu", "2"]))
    assert proc[-1][1] == "new" and proc[-1][2] == "-s" and proc[-1][3].startswith("jivvy-")
    assert api_calls[-1][1]["session"] == proc[-1][3]
    # failed stop must not clear meta
    api_calls.clear()
    monkeypatch.setattr(labctl.subprocess, "call", lambda cmd, **k: 1)
    assert labctl.cmd_colab(Namespace(args=["stop", "-s", "a"])) == 1
    assert api_calls == []
    monkeypatch.setattr(labctl.subprocess, "call", lambda cmd, **k: 0)
    labctl.cmd_colab(Namespace(args=["stop", "-s", "a"]))
    assert api_calls and api_calls[0][0].endswith("/colab/stop")


def test_budget_check_fails_closed(monkeypatch) -> None:
    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(bg, "used_today", boom)
    r = bg.check("colab", 1)
    assert r["allowed"] is False and r["reason"]


def test_spent_error_falls_back_to_ledger(monkeypatch) -> None:
    monkeypatch.setattr(bg, "colab_spent_today", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(bg, "_today_rows", lambda kind: [{"amount": 3.0}])
    assert bg.colab_used_today() == 3.0


def _usage_parts(monkeypatch, *, active, age_s, real=3.0, est=12.0):
    from datetime import datetime, timedelta, timezone
    ts = (datetime.now(timezone.utc) - timedelta(seconds=age_s)).isoformat()
    monkeypatch.setattr(bg, "last_snapshot", lambda: {"created_at": ts, "active": active, "balance": 100.0})
    monkeypatch.setattr(bg, "colab_spent_today", lambda: real)
    monkeypatch.setattr(bg, "_today_rows", lambda kind: [{"amount": est}])
    return bg.colab_usage_parts()


def test_gate_uses_real_when_fresh_and_idle(monkeypatch) -> None:
    p = _usage_parts(monkeypatch, active=0, age_s=60)
    assert p["used"] == 3.0 and p["source"] == "cli" and p["est"] == 12.0


def test_gate_uses_max_when_active_or_stale(monkeypatch) -> None:
    assert _usage_parts(monkeypatch, active=1, age_s=60)["used"] == 12.0
    assert _usage_parts(monkeypatch, active=0, age_s=3600)["used"] == 12.0
