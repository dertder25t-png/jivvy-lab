from __future__ import annotations

from backend.app.services import cli_bridge
from backend.app.services.cli_bridge import _agy_family_entries, resolve_catalog_model


def _fake_agy(monkeypatch):
    models = [{"id": "", "label": "Auto"}] + [
        {"id": f"gemini-4-neon-{e}", "label": e} for e in ("high", "low", "medium", "xhigh")
    ] + [{"id": "gemini-pro-orchestrator", "label": "Orchestrator"}]
    monkeypatch.setattr(cli_bridge, "discover_agy_models", lambda force_refresh=False: models)


def test_catalog_claude_and_default(monkeypatch):
    _fake_agy(monkeypatch)
    cat = cli_bridge.get_model_catalog()
    by_key = {m["key"]: m for m in cat["models"]}
    assert cat["default_key"] == "claude:sonnet-5-5" and cat["default_key"] in by_key
    for k, mid in [("opus-5-5", "claude-opus-5-5"), ("sonnet-5-5", "claude-sonnet-5-5"),
                   ("haiku-5-5", "claude-haiku-5-5"), ("fable-5-2", "claude-fable-5-2")]:
        assert by_key[f"claude:{k}"]["model"] == mid
    assert all("available" in m and m["speed"] in ("fast", "balanced", "deep") for m in cat["models"])
    assert cat["permission_modes"]["agy"]["full"] != "auto"


def test_agy_family_effort_round_trip(monkeypatch):
    _fake_agy(monkeypatch)
    fam = {m["key"]: m for m in _agy_family_entries(cli_bridge.discover_agy_models())}
    neon = fam["agy:gemini-4-neon"]
    assert neon["label"] == "Gemini 4 Neon"
    assert neon["efforts"] == ["low", "medium", "high", "xhigh"]
    for eff in neon["efforts"]:
        assert resolve_catalog_model("agy:gemini-4-neon", eff) == ("agy", f"gemini-4-neon-{eff}")
    assert fam["agy:gemini-pro-orchestrator"]["supports_effort"] is False
    assert resolve_catalog_model("nope:x") is None
