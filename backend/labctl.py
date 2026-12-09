#!/usr/bin/env python3
"""labctl - small CLI for the Jivvy lab API (standard library only).

Base URL from env JIVVY_API (default http://127.0.0.1:8420).
Every request has a hard timeout; if the API is down the command prints an
error and exits non-zero. Use --json for raw output.

Examples:
  python3 backend/labctl.py status
  python3 backend/labctl.py exp create --title "My run" --args --iterations 100
  python3 backend/labctl.py wait exp 44 --until done --max 240
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("JIVVY_API", "http://127.0.0.1:8420").rstrip("/")
TIMEOUT = 20  # seconds per request (<= 30)
WAIT_HARD_MAX = 240  # never wait longer than this (20 min silence limit)


class LabError(Exception):
    pass


def api(method: str, path: str, body=None, params=None):
    url = BASE + path
    if params:
        q = {k: v for k, v in params.items() if v is not None}
        if q:
            url += "?" + urllib.parse.urlencode(q)
    data = None
    headers = {"Accept": "application/json"}
    if os.environ.get("JIVVY_CHAT_SESSION_ID"):
        headers["X-Jivvy-Session"] = os.environ["JIVVY_CHAT_SESSION_ID"]
    if os.environ.get("JIVVY_CHAT_AGENT"):
        headers["X-Jivvy-Agent"] = os.environ["JIVVY_CHAT_AGENT"]
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        try:
            detail = json.loads(detail).get("detail", detail)
        except Exception:
            pass
        raise LabError(f"HTTP {e.code} from {method} {path}: {detail}")
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        reason = getattr(e, "reason", e)
        raise LabError(f"lab API unreachable at {BASE} ({reason}). Is the jivvy-lab service running?")
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        raise LabError(f"non-JSON response from {path}: {raw[:200]}")


def clip(s, n=80):
    s = " ".join(str(s if s is not None else "").split())
    return s if len(s) <= n else s[: n - 3] + "..."


def emit(args, data, text_fn):
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2))
    else:
        text_fn(data)


# ---------- commands ----------

def cmd_health(a):
    d = api("GET", "/api/health")
    def t(d):
        tools = d.get("cli_tools", {})
        print(f"health: {d.get('status')}  api={BASE}")
        print("cli tools: " + ", ".join(f"{k}={'ok' if v.get('installed') else 'MISSING'}" for k, v in tools.items()))
    emit(a, d, t)


def cmd_status(a):
    health = api("GET", "/api/health")
    tel = api("GET", "/api/telemetry")
    exps = api("GET", "/api/experiments")
    watchers = api("GET", "/api/watchers")
    data = {"health": health.get("status"), "telemetry": tel, "experiments": exps, "watchers": watchers}
    def t(_):
        running = [e for e in exps if e["status"] == "running"]
        queued = [e for e in exps if e["status"] in ("queued", "approved", "draft", "paused")]
        alerts = tel.get("unresolved_alerts", [])
        en = [w for w in watchers if w.get("enabled")]
        g = tel.get("egpu", {})
        print(f"health={health.get('status')}  mode={tel.get('resource_mode')}  api={BASE}")
        print(f"GPU: {g.get('status')} present={g.get('present')} busy={g.get('gpu_busy_percent')}% "
              f"vram={g.get('vram_used_mb')}/{g.get('vram_total_mb')}MB  "
              f"RAM={tel.get('ram', {}).get('percent')}%  CPU~{tel.get('cpu', {}).get('percent_est')}%")
        print(f"running ({len(running)}):")
        for e in running:
            print(f"  #{e['id']} {clip(e['title'], 70)}  {limits_line(e)}")
        print(f"queued/draft/paused ({len(queued)}):")
        for e in queued[:8]:
            print(f"  #{e['id']} [{e['status']}] {clip(e['title'], 70)}")
        print(f"unresolved alerts ({len(alerts)}):")
        for x in alerts[:5]:
            print(f"  !{x['id']} {x['severity']} {x['event_type']}: {clip(x['message'], 70)}")
        print(f"enabled watchers ({len(en)}):")
        for w in en:
            print(f"  w{w['id']} {clip(w['name'], 40)} [{w['watch_type']}/{w['interval_s']}s]")
    emit(a, data, t)


def parse_duration(v):
    """'90m', '6h', '2d', '45s' or plain seconds -> int seconds. 0 = none."""
    t = str(v).strip().lower()
    mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    try:
        n = float(t[:-1]) * mult[t[-1]] if t and t[-1] in mult else float(t)
    except ValueError:
        raise LabError(f"bad duration '{v}' (use e.g. 90m, 6h, 2d, 3600 or 0 for none)")
    return int(n)


def fmt_dur(sec):
    if sec is None:
        return "-"
    if sec == 0:
        return "none"
    sec = int(sec)
    d, r = divmod(sec, 86400); h, r = divmod(r, 3600); m, r = divmod(r, 60)
    parts = [f"{d}d" if d else "", f"{h}h" if h else "", f"{m}m" if m else "", f"{r}s" if r and not (d or h) else ""]
    return "".join(parts) or "0s"


def limits_line(e):
    el = e.get("elapsed_s")
    return (f"elapsed={fmt_dur(el) if el is not None else '-'}  max_runtime={fmt_dur(e.get('effective_max_runtime_s'))}"
            f"  stall_timeout={fmt_dur(e.get('effective_stall_timeout_s'))}"
            f"  max_memory={str(e['max_memory_gb']) + 'GB' if e.get('max_memory_gb') is not None else 'none'}")


def exp_row(e):
    return f"#{e['id']} [{e['status']}] p{e.get('priority')} {clip(e['title'], 70)}"


def cmd_exp(a):
    s = a.sub
    if s == "list":
        d = api("GET", "/api/experiments")
        if a.status:
            d = [e for e in d if e["status"] == a.status]
        d = d[: a.limit]
        emit(a, d, lambda d: [print(exp_row(e)) for e in d] or None)
    elif s == "show":
        d = next((e for e in api("GET", "/api/experiments") if e["id"] == a.id), None)
        if not d:
            raise LabError(f"experiment {a.id} not found")
        def t(e):
            for k in ("id", "title", "status", "hypothesis", "script_path", "args_json", "priority",
                      "use_egpu", "compute_budget_s", "effective_max_runtime_s", "effective_stall_timeout_s", "elapsed_s", "limits_note", "locked", "git_commit", "created_at",
                      "started_at", "finished_at", "error_message", "negative_result_notes", "metrics_json",
                      "origin_session_id", "origin_agent", "notify_state"):
                print(f"{k}: {clip(e.get(k), 300)}")
            print("limits: " + limits_line(e) + "  (change: labctl exp limits ID --max-runtime 6h --reason ...)")
        emit(a, d, t)
    elif s == "create":
        if a.file:
            body = json.load(open(a.file) if a.file != "-" else sys.stdin)
        else:
            if not a.title:
                raise LabError("--title or --file required")
            body = {"title": a.title, "hypothesis": a.hypothesis, "script_path": a.script,
                    "args": a.args or [], "priority": a.priority, "use_egpu": not a.no_egpu,
                    "compute_budget_s": a.budget}
            if a.max_runtime is not None:
                body["max_runtime_s"] = parse_duration(a.max_runtime)
            if a.stall_timeout is not None:
                body["stall_timeout_s"] = parse_duration(a.stall_timeout)
            if a.max_memory is not None:
                body["max_memory_gb"] = a.max_memory
            if a.limits_reason:
                body["limits_reason"] = a.limits_reason
            if a.spec:
                body["spec"] = json.loads(a.spec)
        d = api("POST", "/api/experiments", body)
        emit(a, d, lambda e: print("created " + exp_row(e)))
    elif s == "limits":
        body = {"reason": a.reason}
        if a.max_runtime is not None:
            body["max_runtime_s"] = parse_duration(a.max_runtime)
        if a.stall_timeout is not None:
            body["stall_timeout_s"] = parse_duration(a.stall_timeout)
        if a.max_memory is not None:
            body["max_memory_gb"] = a.max_memory
        d = api("PATCH", f"/api/experiments/{a.id}/limits", body)
        emit(a, d, lambda e: print(f"limits updated on #{a.id}: " + limits_line(e)))
    elif s in ("approve", "start", "pause", "resume", "cancel"):
        body = {"approved_by": a.by} if s == "approve" else None
        d = api("POST", f"/api/experiments/{a.id}/{s}", body)
        emit(a, d, lambda e: print(f"{s} ok: " + (exp_row(e) if isinstance(e, dict) and "title" in e else json.dumps(e)[:200])))
    elif s == "logs":
        d = api("GET", f"/api/experiments/{a.id}/logs")
        lines = d.get("log", "").splitlines()[-a.tail:]
        emit(a, {"log": "\n".join(lines)}, lambda _: print("\n".join(lines) if lines else "(no log yet)"))
    elif s == "note":
        d = api("POST", f"/api/experiments/{a.id}/notes", {"negative_result_notes": " ".join(a.text)})
        emit(a, d, lambda _: print(f"note saved on #{a.id}"))


def _meminfo_gb():
    out = {}
    try:
        for line in open("/proc/meminfo"):
            k, _, v = line.partition(":")
            if k in ("MemTotal", "MemAvailable"):
                out[k] = int(v.split()[0]) / 1024 / 1024
    except OSError:
        pass
    return out


def _mem_text(d):
    s, b, ap, sw = d["settings"], d["bounds"], d["applied"], d["swap"]
    for k, v in s.items():
        print(f"{k:20} {v:g}  (bounds {b[k]['min']:g}..{b[k]['max']:g})")
    print("applied cgroup: " + "  ".join(f"{k.replace('cgroup_', '')}={v if v is not None else 'none'}" for k, v in ap.items()))
    print(f"swap: {sw['used_gb']:g}/{sw['total_gb']:g} GB used; helper_installed={sw['helper_installed']}"
          + "".join(f"\n  {x['name']} {x['type']} {x['size_gb']:g} GB (used {x['used_gb']:g})" for x in sw["devices"]))
    for h in d.get("history", [])[:5]:
        print(f"  [{h.get('created_at', '')[:19]}] {h['event_type']}: {clip(h['message'], 110)}")


def _read_cgroup_current_gb():
    # lab cgroup memory.current, via our own cgroup (labctl may run inside the lab service)
    try:
        for line in open("/proc/self/cgroup"):
            if line.startswith("0::"):
                return int(open("/sys/fs/cgroup" + line[3:].strip() + "/memory.current").read()) / 1024 ** 3
    except (OSError, ValueError):
        pass
    return None


def cmd_mem(a):
    s = a.sub
    if s is None:
        emit(a, api("GET", "/api/limits/memory"), _mem_text)
    elif s == "set":
        names = {"memory_high_gb": a.memory_high, "memory_max_gb": a.memory_max, "memory_swap_max_gb": a.swap_max,
                 "memguard_warn_gb": a.memguard_warn, "memguard_kill_gb": a.memguard_kill, "psi_full_kill": a.psi_full_kill}
        body = {k: v for k, v in names.items() if v is not None}
        if not body:
            raise LabError("give at least one --memory-high/--memory-max/--swap-max/--memguard-warn/--memguard-kill/--psi-full-kill")
        body["reason"] = a.reason
        emit(a, api("POST", "/api/limits/memory", body), _mem_text)
    elif s == "swap":
        emit(a, api("POST", "/api/limits/swap", {"size_gb": a.size_gb, "reason": a.reason}), _mem_text)
    elif s == "preflight":
        d = api("GET", "/api/limits/memory")
        st, ap = d["settings"], d["applied"]
        mi = _meminfo_gb()
        cur = _read_cgroup_current_gb()
        limits = []
        if ap.get("cgroup_max_gb") is not None and cur is not None:
            limits.append((ap["cgroup_max_gb"] - cur, f"lab headroom {ap['cgroup_max_gb'] - cur:.1f} GB (cgroup max {ap['cgroup_max_gb']:g} - in use {cur:.1f})",
                           f"raise memory_max_gb (bound max {d['bounds']['memory_max_gb']['max']:g}): labctl mem set --memory-max N --reason ..."))
        if "MemAvailable" in mi:
            h = mi["MemAvailable"] - st["memguard_kill_gb"] - 2
            limits.append((h, f"system headroom {h:.1f} GB (MemAvailable {mi['MemAvailable']:.1f} - guard kill {st['memguard_kill_gb']:g} - 2)",
                           "free RAM, grow swap (labctl mem swap N), or shrink the job"))
        if not limits:
            raise LabError("cannot read memory state for preflight")
        worst = min(limits, key=lambda x: x[0])
        if a.need_gb <= worst[0]:
            print(f"ok: need {a.need_gb:g} GB fits ({worst[1]})")
            return 0
        short = a.need_gb - worst[0]
        print(f"NOT ENOUGH MEMORY: need {a.need_gb:g} GB but {worst[1]}; short by {short:.1f} GB.\nFix: {worst[2]}")
        return 2


def cmd_watch(a):
    s = a.sub
    if s == "list":
        d = api("GET", "/api/watchers")
        def t(d):
            for w in d:
                print(f"w{w['id']} {'on ' if w['enabled'] else 'off'} {clip(w['name'], 40)} "
                      f"[{w['watch_type']} target={clip(w['target'], 30)} on={w.get('trigger_pattern') or '-'} every {w['interval_s']}s "
                      f"session={w.get('session_id')} agent={w['agent']}]")
            if not d:
                print("(no watchers)")
        emit(a, d, t)
    elif s == "add":
        body = {"name": a.name, "watch_type": a.type, "target": a.target, "trigger_pattern": a.pattern,
                "agent": a.agent, "session_id": a.session, "prompt": a.prompt,
                "interval_s": a.interval, "oneshot": a.oneshot}
        if a.on:
            if a.type != "experiment":
                raise LabError("--on only applies to --type experiment")
            body["trigger_pattern"] = a.on
        d = api("POST", "/api/watchers", body)
        emit(a, d, lambda w: print(f"watcher w{w['id']} added ({w['watch_type']}, every {w['interval_s']}s, "
                                   f"session={w.get('session_id')}, agent={w.get('agent')})"))
    elif s == "rm":
        d = api("DELETE", f"/api/watchers/{a.id}")
        emit(a, d, lambda _: print(f"watcher w{a.id} removed"))
    elif s == "trigger":
        d = api("POST", f"/api/watchers/{a.id}/trigger")
        emit(a, d, lambda d: print(f"watcher w{a.id} triggered (queued={d.get('queued')})"))


def cmd_alerts(a):
    if a.check:
        api("POST", "/api/watchdog/check")
    if a.resolve is not None:
        d = api("POST", f"/api/watchdog/resolve/{a.resolve}")
        emit(a, d, lambda _: print(f"alert {a.resolve} resolved"))
        return
    d = api("GET", "/api/watchdog")
    if not a.all:
        d = [x for x in d if not x["resolved"]]
    def t(d):
        for x in d:
            print(f"!{x['id']} {x['severity']} {x['event_type']} {x['created_at'][:19]}: {clip(x['message'], 90)}"
                  + (" [resolved]" if x["resolved"] else ""))
        if not d:
            print("no unresolved alerts")
    emit(a, d, t)


def mem_row(m):
    return f"m{m['id']} [{m['category']}/{m['status']}] {clip(m['title'], 60)} - {clip(m['summary'], 100)}"


def cmd_memory(a):
    s = a.sub
    if s in ("list", "search"):
        params = {"category": getattr(a, "category", None), "limit": a.limit,
                  "q": a.text if s == "search" else None,
                  "status": None if getattr(a, "all", False) else None}
        d = api("GET", "/api/memory", params=params)
        if not getattr(a, "all", False):
            d = [m for m in d if m["status"] != "archived"]
        def t(d):
            for m in d:
                print(mem_row(m))
            if not d:
                print("(no memory entries)")
        emit(a, d, t)
    elif s == "add":
        body = {"category": a.category, "title": a.title, "summary": a.summary, "status": a.status,
                "tags": a.tags or [], "evidence": a.evidence}
        d = api("POST", "/api/memory", body)
        emit(a, d, lambda m: print(("updated existing " if m.get("deduped") else "added ") + mem_row(m)))
    elif s == "update":
        body = {k: v for k, v in {"status": a.status, "summary": a.summary, "evidence": a.evidence,
                                  "title": a.title, "category": a.category, "tags": a.tags}.items() if v is not None}
        if not body:
            raise LabError("nothing to update (use --status/--summary/--title/--category/--tags/--evidence)")
        d = api("PATCH", f"/api/memory/{a.id}", body)
        emit(a, d, lambda m: print("updated " + mem_row(m)))
    elif s == "rm":
        d = api("DELETE", f"/api/memory/{a.id}")
        emit(a, d, lambda _: print(f"memory m{a.id} deleted"))
    elif s == "prune":
        d = api("POST", "/api/memory/prune", params={"max_active": a.max_active})
        emit(a, d, lambda d: print(f"archived {d['archived']}, active now {d['active_remaining']} (cap {d['cap']})"))


def cmd_wait(a):
    mx = max(1, min(a.max, WAIT_HARD_MAX))
    want = {"done": ("completed", "failed", "cancelled"), "running": ("running",)}[a.until]
    start = time.time()
    last_print = -999.0
    status = "?"
    while True:
        e = next((x for x in api("GET", "/api/experiments") if x["id"] == a.id), None)
        if not e:
            raise LabError(f"experiment {a.id} not found")
        status = e["status"]
        el = time.time() - start
        if status in want or (a.until == "running" and status in ("completed", "failed", "cancelled")):
            msg = f"exp #{a.id} reached status '{status}' after {int(el)}s"
            emit(a, {"id": a.id, "status": status, "waited_s": int(el), "reached": True}, lambda _: print(msg))
            return 0 if status != "failed" else 2
        if el + a.poll >= mx:
            msg = f"timeout after {int(el)}s: exp #{a.id} still '{status}' (max {mx}s). Re-run wait or use a watcher."
            emit(a, {"id": a.id, "status": status, "waited_s": int(el), "reached": False}, lambda _: print(msg))
            return 3
        if el - last_print >= 30 or last_print < 0:
            print(f"[{int(el)}s] exp #{a.id} status={status}", flush=True)
            last_print = el
        time.sleep(a.poll)


def cmd_telemetry(a):
    d = api("GET", "/api/telemetry")
    def t(d):
        g = d.get("egpu", {})
        print(f"mode={d.get('resource_mode')} egpu={g.get('status')} busy={g.get('gpu_busy_percent')}% "
              f"vram={g.get('vram_used_mb')}/{g.get('vram_total_mb')}MB")
        print(f"RAM {d['ram'].get('used_mb')}/{d['ram'].get('total_mb')}MB ({d['ram'].get('percent')}%)  "
              f"CPU load1m={d['cpu'].get('load_1m')} (~{d['cpu'].get('percent_est')}%)")
        print("temps: " + json.dumps(d.get("temps", {}))[:200])
    emit(a, d, t)


def cmd_gpu_recover(a):
    d = api("POST", "/api/hardware/egpu-recover")
    emit(a, d, lambda d: print(json.dumps(d)[:600]))


def cmd_git(a):
    d = api("GET", "/api/git/history", params={"limit": a.n})
    def t(d):
        for c in d:
            h = c.get("hash") or c.get("commit_hash") or ""
            print(f"{h[:8]} {clip(c.get('message') or c.get('subject') or '', 90)}")
    emit(a, d, t)


# ---------- approvals / sudo / colab ----------

def _log_approval(kind, summary, outcome):
    try:
        api("POST", "/api/approvals/log", {"kind": kind, "summary": summary[:300], "outcome": outcome})
    except Exception:
        pass  # best effort


def _kdialog_cmd(text):
    kd = shutil.which("kdialog")
    if not kd:
        return None
    return [kd, "--title", "Jivvy Lab \u2014 approval needed", "--yesno", text,
            "--yes-label", "Approve", "--no-label", "Deny"]


def _notify(text):
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "-u", "critical", "Jivvy Lab - approval needed", text[:500]],
                           timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


def _stop(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def _ask_kdialog_only(text, timeout, kind, summary):
    """Old behaviour, used when the lab API is unreachable."""
    cmd = _kdialog_cmd(text)
    if not cmd:
        print("approval unavailable: kdialog not found (treated as not approved)")
        return 3
    _notify(text)
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        print("approval unavailable: could not start dialog (treated as not approved)")
        return 3
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _stop(proc)
        print(f"approval timed out after {timeout}s (not approved)")
        return 3
    if rc == 0:
        print("approved")
        return 0
    if rc == 1:
        print("denied")
        return 1
    print(f"approval unavailable: dialog failed (exit {rc}; treated as not approved)")
    return 3


def _result(status, via):
    if status == "approved":
        print(f"approved via {via}")
        return 0
    if status == "denied":
        print(f"denied via {via}")
        return 1
    print("approval expired (not approved)")
    return 3


def ask_approval(text, timeout=600, kind="approve", detail="", command=""):
    """Approve from the desktop dialog OR the web app. Returns 0 approved, 1 denied, 3 timeout/no answer."""
    summary = clip(text, 200)
    timeout = max(30, min(int(timeout), 3600))
    try:
        row = api("POST", "/api/approvals", {"kind": kind, "summary": summary, "detail": text[:4000] if not detail else detail,
                                              "command": command, "timeout_s": timeout})
        aid = row["id"]
    except (LabError, KeyError):
        return _ask_kdialog_only(text, timeout, kind, summary)
    _notify(text)
    cmd = _kdialog_cmd(text)
    proc = None
    if cmd:
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            proc = None
    deadline = time.time() + timeout
    try:
        while time.time() < deadline + 2:
            if proc is not None:
                rc = proc.poll()
                if rc is not None:
                    proc = None
                    if rc in (0, 1):
                        try:
                            r = api("POST", f"/api/approvals/{aid}/decide",
                                    {"decision": "approve" if rc == 0 else "deny", "via": "desktop"})
                            return _result(r["status"], "desktop")
                        except LabError:
                            r = api("GET", f"/api/approvals/{aid}")  # app probably decided first
                            if r["status"] != "pending":
                                return _result(r["status"], r.get("decided_via") or "app")
                    # dialog failed/crashed (no display): keep waiting for the app
            try:
                r = api("GET", f"/api/approvals/{aid}")
            except LabError:
                r = None
            if r and r["status"] != "pending":
                return _result(r["status"], r.get("decided_via") or "app")
            time.sleep(1)
    finally:
        _stop(proc)
    print(f"approval timed out after {timeout}s (not approved)")
    return 3


def cmd_approvals(a):
    sub = getattr(a, "sub", None) or "list"
    if sub == "deny":
        r = api("POST", f"/api/approvals/{a.id}/decide", {"decision": "deny", "via": "desktop"})
        print(f"#{r['id']} {r['status']}")
        return 0
    if sub == "set-pin":
        return _set_pin()
    d = api("GET", "/api/approvals", params={"status": "pending"})
    def t(d):
        if not d:
            print("no pending approvals")
        for r in d:
            print(f"#{r['id']} [{r['kind']}] {clip(r['summary'], 90)} ({r['seconds_left']}s left)")
    emit(a, d, t)


def _set_pin():
    import getpass
    if not sys.stdin.isatty():
        print("labctl: approvals set-pin must be run by the user in a terminal", file=sys.stderr)
        return 2
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from backend.app.db import init_db
    from backend.app.services import approvals as svc
    init_db()
    if svc.pin_state()["pin_set"]:
        if not svc.verify_pin(getpass.getpass("Current PIN: ")):
            print("labctl: wrong current PIN", file=sys.stderr)
            return 1
    p1 = getpass.getpass("New PIN (4-12 digits): ")
    if not (p1.isdigit() and 4 <= len(p1) <= 12):
        print("labctl: PIN must be 4-12 digits", file=sys.stderr)
        return 1
    if getpass.getpass("Repeat new PIN: ") != p1:
        print("labctl: PINs do not match", file=sys.stderr)
        return 1
    svc.set_pin(p1)
    print("approval PIN saved")
    return 0


def cmd_approve(a):
    return ask_approval(a.text, a.timeout)


def cmd_sudo(a):
    cmd = list(a.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise LabError("no command given: labctl sudo --reason WHY -- CMD ARGS")
    reason = " ".join(a.reason.split())[:120]
    if not reason:
        raise LabError("--reason is required")
    env = dict(os.environ)
    env.setdefault("SUDO_ASKPASS", "/usr/bin/ksshaskpass")
    summary = clip(f"sudo {' '.join(cmd)} -- {reason}", 250)
    _log_approval("sudo", summary, "requested")
    prompt = f"Jivvy Lab needs admin rights: {reason}  \u2014  password for %u:"
    p = subprocess.Popen(["sudo", "-k", "-A", "-p", prompt] + cmd, env=env, stdout=None,
                         stderr=subprocess.PIPE, text=True, errors="replace")
    err = []
    for line in p.stderr:
        err.append(line)
        sys.stderr.write(line)
        sys.stderr.flush()
    rc = p.wait()
    low = "".join(err).lower()
    if rc == 1 and ("incorrect password" in low or "no password was provided" in low):
        _log_approval("sudo", summary, "denied")
    elif rc == 0:
        _log_approval("sudo", summary, "approved")
    else:
        _log_approval("sudo", summary, f"approved_exit{rc}")
    return rc


def _colab_bin():
    home = os.path.expanduser("~/.local/bin/colab")
    if os.path.exists(home):
        return home
    return shutil.which("colab")


def cmd_colab(a):
    args = list(a.args)
    if args and args[0] == "--":
        args = args[1:]
    binp = _colab_bin()
    if not binp:
        raise LabError("colab CLI not found (~/.local/bin/colab)")
    sub = next((x for x in args if not x.startswith("-")), "")
    paid = any(x in ("--gpu", "--tpu", "--high-mem") or x.startswith(("--gpu=", "--tpu=")) for x in args)
    if sub in ("new", "run") and paid:
        try:
            u = subprocess.run([binp, "usage"], capture_output=True, text=True, timeout=30, errors="replace")
            bal = (u.stdout or u.stderr or "").strip()[:400] or "unknown"
        except Exception as e:
            bal = f"unavailable ({type(e).__name__})"
        text = ("Start a paid Colab runtime?\n\n" + "colab " + " ".join(args) + "\n\nBalance: " + bal +
                "\nRemember to stop it: labctl colab stop -s NAME")
        if ask_approval(text, 600, kind="colab") != 0:
            print("colab not started (not approved)")
            return 1
    try:
        return subprocess.call([binp] + args)
    except KeyboardInterrupt:
        return 130


# ---------- parser ----------

def build_parser():
    p = argparse.ArgumentParser(
        prog="labctl", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Control the Jivvy lab via its API. Add --json to any command for raw JSON.\n"
                    "Base URL: env JIVVY_API (default http://127.0.0.1:8420).",
        epilog="Examples:\n  labctl status\n  labctl exp logs 44 --tail 30\n  labctl wait exp 44 --until done --max 240")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="raw JSON output")
    sp = p.add_subparsers(dest="cmd", required=True)

    def add(name, help_, example, parent=sp):
        x = parent.add_parser(name, parents=[common], help=help_, description=help_ + "\n\nExample:\n  " + example,
                              formatter_class=argparse.RawDescriptionHelpFormatter)
        return x

    add("health", "API health and CLI tool availability", "labctl health").set_defaults(fn=cmd_health)
    add("status", "one-screen lab summary", "labctl status").set_defaults(fn=cmd_status)

    e = add("exp", "experiment commands", "labctl exp list --status running")
    es = e.add_subparsers(dest="sub", required=True)
    x = add("list", "list experiments (newest first)", "labctl exp list --status running --limit 10", es)
    x.add_argument("--status"); x.add_argument("--limit", type=int, default=20)
    x = add("show", "show one experiment", "labctl exp show 44", es); x.add_argument("id", type=int)
    x = add("create", "create a draft experiment", 'labctl exp create --title "Run A" --hypothesis "..." --args --iterations 100\n  labctl exp create --file exp.json', es)
    x.add_argument("--file", help="JSON file ('-' for stdin) with the POST /api/experiments body")
    x.add_argument("--title"); x.add_argument("--hypothesis", default="")
    x.add_argument("--script", default="experiments/baseline_benchmark.py")
    x.add_argument("--args", nargs=argparse.REMAINDER, help="script args (put last)")
    x.add_argument("--spec", help="spec JSON string"); x.add_argument("--priority", type=int, default=5)
    x.add_argument("--budget", type=int, default=300, help="compute_budget_s")
    x.add_argument("--no-egpu", action="store_true")
    x.add_argument("--max-memory", type=float, help="per-experiment RAM cap in GB (process group is SIGKILLed above it)")
    x.add_argument("--max-runtime", help="runtime cap, e.g. 90m, 6h, 2d or seconds; 0 = no cap (default: --budget)")
    x.add_argument("--stall-timeout", help="kill after this long with no log output, e.g. 2h; 0 = never (default: global)")
    x.add_argument("--limits-reason", default="", help="why you chose these limits")
    for name in ("approve", "start", "pause", "resume", "cancel"):
        x = add(name, f"{name} an experiment", f"labctl exp {name} 44", es); x.add_argument("id", type=int)
        if name == "approve":
            x.add_argument("--by", default="researcher")
    x = add("limits", "change time limits of an experiment (also while running)", 'labctl exp limits 44 --max-runtime 6h --stall-timeout 0 --reason "4 tests share the GPU, ~3x slower"', es)
    x.add_argument("id", type=int); x.add_argument("--max-runtime"); x.add_argument("--stall-timeout")
    x.add_argument("--max-memory", type=float, help="GB")
    x.add_argument("--reason", required=True)
    x = add("logs", "tail an experiment log", "labctl exp logs 44 --tail 50", es)
    x.add_argument("id", type=int); x.add_argument("--tail", type=int, default=40)
    x = add("note", "save a (negative-result) note on an experiment", 'labctl exp note 44 "no gain over baseline"', es)
    x.add_argument("id", type=int); x.add_argument("text", nargs="+")
    e.set_defaults(fn=cmd_exp)

    w = add("watch", "watcher commands", "labctl watch list")
    ws = w.add_subparsers(dest="sub", required=True)
    add("list", "list watchers", "labctl watch list", ws)
    x = add("add", "add a watcher", 'labctl watch add --name "exp44 done" --type experiment --target 44 --interval 60 --prompt "Summarise exp 44 result" --oneshot', ws)
    x.add_argument("--name", required=True)
    x.add_argument("--type", default="periodic", choices=["log_file", "experiment", "periodic"])
    x.add_argument("--target", default=""); x.add_argument("--pattern", default="", help="trigger_pattern")
    x.add_argument("--interval", type=int, default=60, help="seconds (min 10)")
    x.add_argument("--prompt", required=True); x.add_argument("--agent", default=None, choices=["agy", "claude", "gemini"], help="default: auto (this chat's agent)")
    x.add_argument("--session", default=None, help="default: auto (this chat session)"); x.add_argument("--oneshot", action="store_true")
    x.add_argument("--on", choices=["done", "any"], default=None, help="experiment watchers: done = fire once when finished (default), any = every status change")
    for name in ("rm", "trigger"):
        x = add(name, f"{name} a watcher", f"labctl watch {name} 3", ws); x.add_argument("id", type=int)
    w.set_defaults(fn=cmd_watch)

    mm = add("mem", "memory/swap safety limits (hard bounds are enforced by the Lab)", "labctl mem\n  labctl mem set --memory-max 20 --memguard-kill 3 --reason \"bigger model\"\n  labctl mem swap 16 --reason \"...\"\n  labctl mem preflight 12")
    mms = mm.add_subparsers(dest="sub")
    x = add("set", "change limits (must stay inside the shown bounds)", 'labctl mem set --memory-max 20 --reason "7B QLoRA needs 14 GB"', mms)
    for f in ("memory-high", "memory-max", "swap-max", "memguard-warn", "memguard-kill"):
        x.add_argument("--" + f, type=float, help="GB")
    x.add_argument("--psi-full-kill", type=float, help="percent")
    x.add_argument("--reason", required=True)
    x = add("swap", "resize the swap file (2..32 GB, needs the root helper)", 'labctl mem swap 16 --reason "load 14B model"', mms)
    x.add_argument("size_gb", type=int); x.add_argument("--reason", required=True)
    x = add("preflight", "exit 0 if NEED_GB fits, else exit 2 with what to change", "labctl mem preflight 12", mms)
    x.add_argument("need_gb", type=float)
    mm.set_defaults(fn=cmd_mem)

    x = add("alerts", "list unresolved watchdog alerts", "labctl alerts --check\n  labctl alerts --resolve 60")
    x.add_argument("--resolve", type=int, metavar="ID"); x.add_argument("--check", action="store_true", help="run a watchdog check first")
    x.add_argument("--all", action="store_true", help="include resolved"); x.set_defaults(fn=cmd_alerts)

    m = add("memory", "research memory commands", "labctl memory search vulkan")
    ms = m.add_subparsers(dest="sub", required=True)
    x = add("list", "list memory (newest first, archived hidden)", "labctl memory list --category discovery --limit 20", ms)
    x.add_argument("--category"); x.add_argument("--limit", type=int, default=20); x.add_argument("--all", action="store_true", help="include archived")
    x = add("search", "search title/summary/evidence", "labctl memory search vulkan", ms)
    x.add_argument("text"); x.add_argument("--limit", type=int, default=20); x.add_argument("--all", action="store_true")
    x = add("add", "add (or update same category+title)", 'labctl memory add --category discovery --title "T" --summary "S"', ms)
    x.add_argument("--category", required=True, help="paper|discovery|idea|failed_approach|hypothesis|next_step|environment (any short word works)")
    x.add_argument("--title", required=True); x.add_argument("--summary", required=True)
    x.add_argument("--status", default="active"); x.add_argument("--tags", nargs="*"); x.add_argument("--evidence", default="")
    x = add("update", "update a memory entry", 'labctl memory update 12 --status archived', ms)
    x.add_argument("id", type=int)
    for f in ("status", "summary", "evidence", "title", "category"):
        x.add_argument("--" + f)
    x.add_argument("--tags", nargs="*")
    x = add("rm", "delete a memory entry (prefer update --status archived)", "labctl memory rm 12", ms); x.add_argument("id", type=int)
    x = add("prune", "archive oldest non-pinned entries beyond the cap", "labctl memory prune --max-active 300", ms)
    x.add_argument("--max-active", type=int, default=None)
    m.set_defaults(fn=cmd_memory)

    x = add("wait", "poll an experiment (max 240s per call)", "labctl wait exp 44 --until done --max 240")
    x.add_argument("what", choices=["exp"]); x.add_argument("id", type=int)
    x.add_argument("--until", choices=["done", "running"], default="done")
    x.add_argument("--max", type=int, default=240, help="seconds, capped at 240")
    x.add_argument("--poll", type=float, default=5.0); x.set_defaults(fn=cmd_wait)

    add("telemetry", "hardware telemetry snapshot", "labctl telemetry").set_defaults(fn=cmd_telemetry)
    add("gpu-recover", "try to recover the eGPU", "labctl gpu-recover").set_defaults(fn=cmd_gpu_recover)
    g = add("git", "git history", "labctl git log -n 10"); gs = g.add_subparsers(dest="sub", required=True)
    x = add("log", "recent commits", "labctl git log -n 10", gs); x.add_argument("-n", type=int, default=10)
    g.set_defaults(fn=cmd_git)
    x = add("approve", "ask the user to approve an action via desktop dialog (exit 0 yes, 1 deny, 3 no answer)",
            'labctl approve "Delete ~/old-data (12 GB) to free disk" --timeout 600')
    x.add_argument("text"); x.add_argument("--timeout", type=int, default=600); x.set_defaults(fn=cmd_approve)
    x = add("approvals", "list pending approvals, deny one, or set the web-app PIN (laptop terminal only)",
            "labctl approvals | labctl approvals deny 5 | labctl approvals set-pin")
    xs = x.add_subparsers(dest="sub")
    add("list", "pending approvals", "labctl approvals list", xs)
    y = add("deny", "deny a pending approval", "labctl approvals deny 5", xs); y.add_argument("id", type=int)
    add("set-pin", "set/change the PIN used to approve from the web app (interactive terminal only)", "labctl approvals set-pin", xs)
    x.set_defaults(fn=cmd_approvals)
    x = add("sudo", "run a command as root; the user types the password in a desktop prompt",
            'labctl sudo --reason "install nvidia driver" -- apt install -y foo')
    x.add_argument("--reason", required=True); x.add_argument("command", nargs=argparse.REMAINDER)
    x.set_defaults(fn=cmd_sudo)
    x = add("colab", "run the google-colab-cli (paid GPU/TPU starts need user approval)", "labctl colab run --gpu T4 train.py")
    x.add_argument("args", nargs=argparse.REMAINDER); x.set_defaults(fn=cmd_colab)
    return p


def main(argv=None) -> int:
    a = build_parser().parse_args(argv)
    try:
        r = a.fn(a)
        return r or 0
    except LabError as e:
        print(f"labctl error: {e}", file=sys.stderr)
        return 1
    except (json.JSONDecodeError, OSError) as e:
        print(f"labctl error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
