"""Warm domain "brains" for a single-slot (-np 1) server.

A brain is the caller's system prompt plus a generic domain playbook (prompts/brains/). The router runs on the CPU.
Two ways to keep the four prefixes warm:
  restore  (-np 1)  warm() processes each prefix once and saves slot 0 to tmpfs; restore() loads the routed one per request.
  pin      (-np 4)  warm_pinned() puts each prefix in its own slot; requests then ask for that slot (id_slot).

  python -m src.brains lora-flags          # llama-server flags for the adapters named in the registry (if any)
"""
import json
import sys
import time
import urllib.request
from functools import lru_cache

import yaml

from .config import cfg, path

REGISTRY = "prompts/brains/registry.yaml"
_WARMED = {}   # domain -> tokens saved


@lru_cache(maxsize=1)
def registry() -> dict:
    return yaml.safe_load(path(REGISTRY).read_text())


def system_for(domain: str, base_system: str) -> str:
    playbook = path("prompts/brains/" + registry()["brains"][domain]["playbook"]).read_text().strip()
    return f"{base_system}\n\n{playbook}"


def _loras() -> list:
    return [d for d, b in registry()["brains"].items() if b.get("lora_path")]


def lora_for(domain: str):
    """Per-request adapter setting for llama-server, or None while no brain names an adapter."""
    names = _loras()
    if not names:
        return None
    return [{"id": i, "scale": float(registry()["brains"][d].get("lora_scale", 1.0)) if d == domain else 0.0}
            for i, d in enumerate(names)]


def lora_flags() -> str:
    names = _loras()
    if not names:
        return ""
    return " ".join(f"--lora {registry()['brains'][d]['lora_path']}" for d in names) + " --lora-init-without-apply"


def _post(model_key: str, route: str, body: dict) -> dict:
    base = cfg()["models"][model_key]["url"].rsplit("/v1", 1)[0]
    req = urllib.request.Request(base + route, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def _prefix(model_key: str, system: str) -> str:
    """The chat template's rendering of the conversation, cut right after the system text."""
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": "\x01"}]}
    kwargs = cfg()["models"][model_key].get("template_kwargs")
    if kwargs:
        body["chat_template_kwargs"] = kwargs
    text = _post(model_key, "/apply-template", body)["prompt"]
    tail = system.strip()[-80:]
    end = text.index(tail) + len(tail)
    return text[:end]


def warm(model_key: str, base_system: str) -> dict:
    """Process and save every brain's prefix. Returns {domain: (tokens, warm_ms, save_ms)}."""
    path(registry()["slot_dir"]).mkdir(parents=True, exist_ok=True)   # absolute path: path() returns it unchanged
    out = {}
    for d in registry()["brains"]:
        prefix = _prefix(model_key, system_for(d, base_system))
        prefix = prefix.removeprefix("<bos>")   # /completion adds BOS itself; drop the template's literal copy
        t0 = time.perf_counter()
        _post(model_key, "/completion", {"prompt": prefix, "n_predict": 0, "id_slot": 0, "cache_prompt": True})
        t1 = time.perf_counter()
        saved = _post(model_key, "/slots/0?action=save", {"filename": f"{model_key}-{d}.bin"})
        t2 = time.perf_counter()
        _WARMED[d] = saved.get("n_saved")
        out[d] = dict(tokens=saved.get("n_saved"), bytes=saved.get("n_written"),
                      warm_ms=round((t1 - t0) * 1000, 1), save_ms=round((t2 - t1) * 1000, 1))
    return out


def slot_of(domain: str) -> int:
    return list(registry()["brains"]).index(domain)


def warm_pinned(model_key: str, base_system: str) -> dict:
    """Process each brain's prefix in its own slot (server needs -np >= number of brains)."""
    out = {}
    for d in registry()["brains"]:
        prefix = _prefix(model_key, system_for(d, base_system)).removeprefix("<bos>")
        t0 = time.perf_counter()
        r = _post(model_key, "/completion", {"prompt": prefix, "n_predict": 0, "id_slot": slot_of(d), "cache_prompt": True})
        out[d] = dict(slot=slot_of(d), tokens=(r.get("timings") or {}).get("prompt_n"),
                      warm_ms=round((time.perf_counter() - t0) * 1000, 1))
    return out


def restore(model_key: str, domain: str) -> float:
    """Load a warmed brain into slot 0; returns the client-side milliseconds it took."""
    t0 = time.perf_counter()
    _post(model_key, "/slots/0?action=restore", {"filename": f"{model_key}-{domain}.bin"})
    return round((time.perf_counter() - t0) * 1000, 1)


def user_text(t: dict) -> str:
    """What a user would type for an eval task. Leaves out the harness's ```ts/```tsx line, which names the topic."""
    return "\n".join([t["prompt"], t.get("must_export") or "", t.get("example") or "", t.get("broken_code") or "",
                      *t["criteria"]])


if __name__ == "__main__":
    if sys.argv[1:] == ["lora-flags"]:
        print(lora_flags())
    else:
        sys.exit(__doc__)
