"""Minimal client for llama-server's OpenAI-compatible API (no extra dependencies)."""
import json
import os
import time
import urllib.request

from .config import cfg


def require_up(model_key: str) -> None:
    """Exit the run (no stats row) if the model server does not answer /health."""
    base = cfg()["models"][model_key]["url"].rsplit("/v1", 1)[0]
    try:
        with urllib.request.urlopen(f"{base}/health", timeout=10) as r:
            if r.status == 200:
                return
    except OSError:
        pass
    raise SystemExit(f"model server at {base} is down: run aborted, nothing logged "
                     "(check: journalctl --user -u sc-gen | grep -i oom)")


def is_thinking(model_key: str) -> bool:
    """True for model entries whose chat template is told to think (config.yaml template_kwargs)."""
    return bool(cfg()["models"][model_key].get("template_kwargs", {}).get("enable_thinking"))


def chat(model_key: str, messages: list, max_tokens=1024, temperature=0, seed=None, stop=None, prefill=None, id_slot=None, lora=None, extra=None) -> dict:
    """stop: optional list of stop strings. prefill: text the assistant reply starts with (sent as a trailing
    assistant message; the server continues it; our llama-server build returns the prefill as the start of the text)."""
    m = cfg()["models"][model_key]
    thinking = is_thinking(model_key)
    if thinking:  # a fence prefill or a fence stop would land inside / cut the reasoning trace
        prefill, stop = None, None
        max_tokens = max(max_tokens, m.get("min_max_tokens", 0))
    if prefill:
        messages = messages + [{"role": "assistant", "content": prefill}]
    body = {"model": m["name"], "messages": messages,
            "max_tokens": max_tokens, "temperature": temperature}
    if seed is not None:
        body["seed"] = seed
    if "template_kwargs" in m:  # e.g. Granite: enable_thinking / low_effort (needs llama-server --jinja)
        body["chat_template_kwargs"] = m["template_kwargs"]
    if "top_p" in m and temperature:  # model-card sampling, only for sampled (non-greedy) requests
        body["top_p"] = m["top_p"]
    if stop:
        body["stop"] = list(stop)
    if id_slot is not None:   # llama-server: run this request in that slot (Run 24 longest-job-first scheduling)
        body["id_slot"] = id_slot
    if lora:                  # per-request LoRA scales [{"id", "scale"}] (src/brains.py registry)
        body["lora"] = lora
    if "extra" in m:          # per-model request fields from config.yaml (e.g. a fixed thinking budget)
        body.update(m["extra"])
    if extra:                 # per-request server fields, e.g. top_k, reasoning_budget_tokens (src/moonshot.py)
        body.update(extra)
    log = os.environ.get("STREAMCODER_LOG_REQUESTS")
    if log:  # debug aid, off by default: one JSON line per request
        try:
            with open(log, "a") as f:
                f.write(json.dumps({"model": body["model"], "temperature": temperature, "seed": seed,
                                    "max_tokens": max_tokens,
                                    "messages": [{"role": x["role"], "head": x["content"][:80]} for x in messages]}) + "\n")
        except OSError:
            pass
    req = urllib.request.Request(f"{m['url']}/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.load(r)
    usage = data.get("usage", {})
    t1 = time.time()
    secs = t1 - t0
    msg = data["choices"][0]["message"]
    return {
        "text": msg.get("content") or "",
        "reasoning": msg.get("reasoning_content") or "",
        "finish_reason": data["choices"][0].get("finish_reason"),
        "seconds": round(secs, 2),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "tokens_per_sec": round((usage.get("completion_tokens") or 0) / secs, 1) if secs else None,
        "timings": data.get("timings"),     # llama-server: prompt_ms, predicted_ms, cache_n, ... (telemetry)
        "id_slot": data.get("id_slot"),
        "t0": t0, "t1": t1,
    }


def count_tokens(model_key: str, text: str) -> int:
    """Token count of `text` by the running server (0 for empty text or if the server cannot say)."""
    if not text:
        return 0
    base = cfg()["models"][model_key]["url"].rsplit("/v1", 1)[0]
    req = urllib.request.Request(f"{base}/tokenize", json.dumps({"content": text}).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return len(json.load(r)["tokens"])
    except (OSError, ValueError, KeyError):
        return 0
