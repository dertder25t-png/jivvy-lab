from src import brains, router


def test_manual_mode_passes_through():
    assert router.route_domain("anything", "node")["domain"] == "node"


def test_auto_rules():
    assert router.route_domain("Write a React hook that uses useEffect and returns the window width")["domain"] == "react"
    assert router.route_domain("Using node:fs, list every directory under a folder")["domain"] == "node"
    assert router.route_domain("Write a generic TypeScript type that makes keys readonly")["domain"] == "ts"


def test_every_brain_keeps_the_base_system_first():
    for d in brains.registry()["brains"]:
        s = brains.system_for(d, "BASE")
        assert s.startswith("BASE\n\n") and len(s.split()) > 150
    assert brains.lora_for("ts") is None and brains.lora_flags() == ""
