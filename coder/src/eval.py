"""Scoreboard: runs TypeScript / React / Node tasks and grades answers with real tests.

Each task in data/eval/tasks.jsonl has a prompt, requirements ("criteria") and a status.
Tasks with status "ready" have a folder in data/eval/tasks/<id>/ containing:
  reference.ts(x)        a known-good solution (proves the tests are passable)
  solution.test.ts(x)    hidden tests (vitest). They import from "./solution".

Grading an answer = strict type check (tsc, strict mode) + hidden tests (vitest).
The model sees the prompt and requirements, never the tests or the reference.

Usage:
  python -m src.eval --reference                      # sanity check: references must pass
  python -m src.eval --model 7b --label baseline       # plain model
  python -m src.eval --model 7b --stream --label "..."  # model + router + library
  python -m src.eval --list                           # show task status counts
Needs: cd evalkit && npm install   (once)
"""
import argparse
import json
import re
import shutil
import os
import signal
import subprocess
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from . import freeze, llm
from .config import cfg, path

TASKS = "data/eval/tasks.jsonl"
KIT = path("evalkit")

SYSTEM = ("You are a careful TypeScript engineer. Answer with ONE fenced code block containing the "
          "complete module. Use named exports exactly as requested, strict TypeScript, no `any` "
          "unless the signature requires it, and no extra dependencies beyond React and Node built-ins.")


def load_tasks():
    return [json.loads(l) for l in path(TASKS).read_text().splitlines() if l.strip()]


def task_dir(t) -> Path:
    return path(f"data/eval/tasks/{t['id']}")


def ext(t) -> str:
    return ".tsx" if t["topic"] == "react" else ".ts"


def build_prompt(t) -> str:
    parts = [t["prompt"]]
    if t.get("must_export"):
        parts.append(f"Must export: {t['must_export']}")
    if t.get("example"):
        parts.append(f"Example:\n```ts\n{t['example']}\n```")
    if t.get("broken_code"):
        parts.append(f"Here is the current broken code:\n```ts\n{t['broken_code']}\n```")
    parts.append("Requirements:\n" + "\n".join(f"- {c}" for c in t["criteria"]))
    lang = "tsx" if t["topic"] == "react" else "ts"
    parts.append(f"Reply with the full module in one ```{lang} code block.")
    if cfg()["eval"].get("format_rules", False):
        # Repeated at the very end so it comes AFTER any reference recipes (stream mode).
        parts.append("Output rules (follow exactly):\n"
                     f"- One ```{lang} code block containing the complete module, nothing else needed.\n"
                     "- Use `export` on every name the task asks for (named exports, no `export default`).\n"
                     "- Strict TypeScript: no implicit `any`, narrow `unknown` before use.\n"
                     "- In `catch (error)` the `error` is `unknown`: use `if (error instanceof Error)` before reading `.name` or `.message`.\n"
                     "- Only React and Node built-ins (`node:` modules); no other packages.")
    return "\n\n".join(parts)


def extract_code(text: str) -> str:
    blocks = re.findall(r"```(?:tsx?|typescript|jsx?|javascript)?[^\n]*\n(.*?)```", text, re.S)
    return max(blocks, key=len) if blocks else text


def _tail(s: str, n=3) -> str:
    lines = [l for l in s.strip().splitlines() if l.strip()]
    return " | ".join(lines[-n:])[:300]


NODE_JOBS = int(os.environ.get("SC_NODE_JOBS", 3))  # override only for timing diagnostics; concurrent tsc/vitest processes (each vitest is capped at 4 workers in vitest.config.ts)
NODE_HEAP_MB = 1536    # V8 heap cap per node process
_NODE_SLOTS = threading.BoundedSemaphore(NODE_JOBS)
_NODE_ENV = {**os.environ, "NODE_OPTIONS": f"--max-old-space-size={NODE_HEAP_MB}"}


def _use_native_tsc(cmd):
    """overnight step 3: the native TypeScript 7 compiler (evalkit/node_modules/.bin/tsc7, npm alias typescript7) gives
    identical error counts to 5.9.3 on 45 tasks x 8 candidates and runs ~6x faster. SC_TSC=5 forces the old one."""
    if os.environ.get("SC_TSC") != "5" and cmd and str(cmd[0]).endswith("/.bin/tsc"):
        native = Path(cmd[0]).with_name("tsc7")
        if native.exists():
            return [str(native), *cmd[1:]]
    return cmd


def _run(cmd, timeout):
    """subprocess.run, but on timeout kill the whole process group: vitest's worker
    processes would otherwise keep spinning on an infinite loop after the parent dies."""
    cmd = _use_native_tsc(cmd)
    with _NODE_SLOTS:  # memory lockdown: at most NODE_JOBS tsc/vitest processes at once
        p = subprocess.Popen(cmd, cwd=KIT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True, env=_NODE_ENV)
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            raise
        finally:
            try:  # no stray workers left behind, even on success
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


# Only errors in the TEST file's import of "./solution" mean the expected export is missing.
# Bad imports inside the solution itself (e.g. 'node:crypto' member, missing npm package) are type errors.
_MISSING_TSC = re.compile(r"solution\.test\.tsx?\(\d+,\d+\): error TS(2305|2306|2307|2614|2724)\b")
_MISSING_RUNTIME = re.compile(r"is not a function|is not a constructor|Element type is invalid|"
                              r"does not provide an export named|is not a module|is not iterable")


def categorize(passed: bool, error: str) -> str | None:
    """Failure category from the (full) error text: missing-export, type-error, test-fail, timeout."""
    if passed:
        return None
    if error == "timeout":
        return "timeout"
    if error.startswith("type error"):
        return "missing-export" if _MISSING_TSC.search(error) else "type-error"
    if _MISSING_RUNTIME.search(error):
        return "missing-export"
    return "test-fail"


def _short_with_cause(prefix: str, short: str, full: str):
    """(False, saved_error, category). If the category comes from a line the short tail
    dropped, put that line first, so categorize(saved_error) always equals the live category."""
    cat = categorize(False, prefix + full)
    if categorize(False, prefix + short) != cat:
        pat = _MISSING_TSC if prefix.startswith("type") else _MISSING_RUNTIME
        line = next((l.strip() for l in full.splitlines() if pat.search(l)), "")
        short = f"{line} | {short}" if line else short
    return False, prefix + short, cat


def _write_tsconfig(t, run: Path):
    tsconfig = {"extends": "../../tsconfig.base.json", "include": ["./*.ts", "./*.tsx"]}
    if t["topic"] == "react":
        # Browser code: setTimeout returns number (DOM), not NodeJS.Timeout. The shim keeps
        # code that annotates timers as NodeJS.Timeout compiling too, so both idioms pass.
        tsconfig["compilerOptions"] = {"types": []}
        (run / "node-shim.d.ts").write_text("declare namespace NodeJS { type Timeout = number; }\n")
    (run / "tsconfig.json").write_text(json.dumps(tsconfig))


_ID = r"[A-Za-z_$][\w$]*"

def _strip_brackets(s: str) -> str:
    out, depth = [], 0
    for ch in s:
        if ch in "([{<": depth += 1
        elif ch in ")]}>" and depth: depth -= 1; continue
        if depth == 0: out.append(ch)
    return "".join(out)

def required_exports(t) -> list[str]:
    """Names the PROMPT says to export (prompt text + must_export only; never the tests)."""
    must = t.get("must_export")
    if must:
        names = re.findall(r"`(" + _ID + r")", must)
    else:
        first = re.split(r"(?<=[.?!])\s", t["prompt"].strip(), 1)[0]
        m = re.search(r"\b(?:[Ee]xport|Fix)\b(.*)", first)
        if not m:
            return []
        clause = re.split(r"\b(?:where|which|that|so|returning|rendering|containing|wrapping|"
                          r"supporting|displaying|accepting|showing|using|with)\b", _strip_brackets(m.group(1)))[0]
        clause = re.sub(r":[^,;]*", "", clause)  # drop return/param types after ':'
        # identifiers with an inner capital (camelCase / PascalCase) are code names, not English
        names = [n for n in re.findall(_ID, clause) if re.search(r"[a-z][A-Z]", n)]
    seen = []
    for n in names:
        if n not in seen: seen.append(n)
    return seen


def missing_exports(t, code: str) -> list[str]:
    """Required names (from the prompt) that the code does not export by name."""
    out = []
    for n in required_exports(t):
        decl = re.search(r"export\s+(?:declare\s+)?(?:async\s+)?(?:abstract\s+)?(?:function\*?|const|let|var|class|"
                         r"interface|type|enum)\s+" + re.escape(n) + r"\b", code)
        listed = any(re.search(r"(?<![\w$])" + re.escape(n) + r"(?![\w$])", grp)
                     for grp in re.findall(r"export\s+(?:type\s+)?\{([^}]*)\}", code))
        if not (decl or listed):
            out.append(n)
    return out


def compile_alone(t, code: str, max_lines=15) -> str:
    """Type-check the solution ON ITS OWN (no test file), same compiler settings as grading.
    Returns compiler errors ('' if clean). Safe to show the model: nothing about the hidden tests."""
    run = KIT / ".runs" / f"{t['id']}--tsc"
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True)
    (run / f"solution{ext(t)}").write_text(code)
    _write_tsconfig(t, run)
    try:
        tsc = _run([str(KIT / "node_modules" / ".bin" / "tsc"), "-p", str(run / "tsconfig.json")],
                   cfg()["eval"]["timeout_seconds"] * 6)
    except subprocess.TimeoutExpired:
        return ""
    if tsc.returncode == 0:
        return ""
    lines = [re.sub(r"^.*?(solution\.tsx?\()", r"\1", l) for l in tsc.stdout.splitlines() if l.strip()]
    return "\n".join(lines[:max_lines])


def run_tests(t, code: str):
    """Returns (passed, short_error)."""
    return run_tests_cat(t, code)[:2]


def run_tests_cat(t, code: str):
    """Returns (passed, short_error, category); category is classified from the full output."""
    run = KIT / ".runs" / t["id"]
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True)
    (run / f"solution{ext(t)}").write_text(code)
    for f in task_dir(t).glob("solution.test.*"):
        shutil.copy(f, run / f.name)
    _write_tsconfig(t, run)
    bin_ = KIT / "node_modules" / ".bin"
    timeout = cfg()["eval"]["timeout_seconds"]
    try:
        tsc = _run([str(bin_ / "tsc"), "-p", str(run / "tsconfig.json")], timeout * 6)
        if tsc.returncode != 0:
            return _short_with_cause("type error: ", _tail(tsc.stdout, 2), tsc.stdout)
        vt = _run([str(bin_ / "vitest"), "run", f".runs/{t['id']}"], timeout * 6)
        if vt.returncode != 0:
            fails = re.findall(r"FAIL .*?> (.+)", vt.stdout + vt.stderr)
            full = vt.stdout + vt.stderr
            return _short_with_cause("test failed: ", "; ".join(fails[:2]) or _tail(full), full)
        return True, "", None
    except subprocess.TimeoutExpired:
        return False, "timeout", "timeout"


def vram_used_mb():
    """VRAM in use on AMD cards (Linux sysfs). Biggest card's number, or None."""
    vals = []
    for f in Path("/sys/class/drm").glob("card*/device/mem_info_vram_used"):
        try:
            vals.append(int(f.read_text()) // 2**20)
        except (OSError, ValueError):
            pass
    return max(vals) if vals else None


def _git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=path("."),
                              capture_output=True, text=True).stdout.strip() or None
    except OSError:
        return None


def _git_dirty():
    """True if the coder directory has uncommitted changes (stats/ ignored: every run changes it). None if git fails."""
    try:
        p = subprocess.run(["git", "status", "--porcelain", "--", ".", ":(exclude)stats"], cwd=path("."),
                           capture_output=True, text=True)
    except OSError:
        return None
    return bool(p.stdout.strip()) if p.returncode == 0 else None


def stratified_slice(tasks: list, n: int) -> list:
    """Deterministic n-task sample, proportional over topic x difficulty (largest remainder),
    evenly spaced by id inside each group. Keeps the original task order."""
    if n >= len(tasks):
        return tasks
    groups = {}
    for t in tasks:
        groups.setdefault((t["topic"], t["difficulty"]), []).append(t["id"])
    quota = {k: n * len(v) / len(tasks) for k, v in groups.items()}
    take = {k: int(q) for k, q in quota.items()}
    for k in sorted(groups, key=lambda k: (take[k] - quota[k], k))[:n - sum(take.values())]:
        take[k] += 1
    keep = set()
    for k, ids in groups.items():
        ids = sorted(ids)
        keep.update(ids[int((i + 0.5) * len(ids) / take[k])] for i in range(take[k]))
    return [t for t in tasks if t["id"] in keep]


def timing(info: dict, gen_wall: float, grade_s: float) -> dict:
    """Split one task's time: llm_s = model requests, harness_s = tsc / vitest / probes, wall_s = everything."""
    if "t_llm" in info:   # tdd / arch / cond record their own split
        llm_s = info["t_llm"]
        harness = sum(info.get(k) or 0 for k in ("t_tsc", "t_vitest", "t_other"))
    else:                 # plain / stream / brains
        llm_s = info.get("llm_s", 0)
        harness = info.get("t_tsc_repair", 0)
    return dict(llm_s=round(llm_s, 2), harness_s=round(harness + grade_s, 2), wall_s=round(gen_wall + grade_s, 2))


def _mode(a):
    if getattr(a, "mode", None):
        return a.mode
    if getattr(a, "arch", None):
        b = f" b{a.budget}" if a.arch == "think" else ""
        return f"arch {a.arch}{b} ({a.think_sampling})"
    if a.tdd:
        k, flt = getattr(a, "tdd_k", 4), getattr(a, "tdd_filter", False)
        fast = getattr(a, "tdd_fast", False)
        ljf = getattr(a, "tdd_ljf", False)
        if k != 4 or flt or fast or ljf:
            return (f"tdd k{k}" + ("+filter" if flt else "") + ("+fast" if fast else "") + (f"+ljf np{a.tdd_np}" if ljf else "")
                    + ("+repair" if a.tdd_repair else ""))
        return "tdd+repair" if a.tdd_repair else "tdd"
    if getattr(a, "brains", None):
        return f"brains {a.brains} ({a.brain_warm})"
    return "stream" if a.stream else "plain"


def record_run(a, results, detail_file, extra=None, append=True):
    """Build one summary row; write it to --summary-json and, if append, to stats/runs.jsonl (the project's history)."""
    n = len(results)
    rate = lambda rs: round(sum(r["passed"] for r in rs) / len(rs), 3) if rs else None  # noqa: E731
    tps = [r["tokens_per_sec"] for r in results if r.get("tokens_per_sec")]
    vram = [r["vram_mb"] for r in results if r.get("vram_mb")]
    row = {
        "date": time.strftime("%Y-%m-%d %H:%M"), "label": a.label, "model": a.model,
        "model_file": a.model_file, "mode": _mode(a), "tasks": n,
        "pass_rate": rate(results),
        "easy": rate([r for r in results if r["difficulty"] == "easy"]),
        "hard": rate([r for r in results if r["difficulty"] == "hard"]),
        **{t: rate([r for r in results if r["topic"] == t]) for t in ("typescript", "react", "node")},
        "avg_seconds": round(sum(r["seconds"] for r in results) / n, 2),
        "tokens_per_sec": round(sum(tps) / len(tps), 1) if tps else None,
        "peak_vram_mb": max(vram) if vram else None,
        "fail_categories": dict(Counter(r["category"] for r in results if r.get("category"))),
        "commit": _git_commit(), "details": f"results/{detail_file}",
    }
    row["git_commit"] = row["commit"]
    row["git_dirty"] = _git_dirty()
    for key in ("llm_s", "harness_s", "wall_s"):   # mean per task; avg_seconds keeps its old per-mode meaning
        vals = [r[key] for r in results if r.get(key) is not None]
        row[key] = round(sum(vals) / len(vals), 2) if vals else None
    server = getattr(a, "backend_info", None)
    if server:
        row["backend"], row["backend_info"] = server["backend"], server
    if getattr(a, "slice", 0):
        row["slice"] = a.slice
    if extra:
        row.update(extra)
    if getattr(a, "summary_json", None):
        Path(a.summary_json).write_text(json.dumps(row))
    if not append:
        print("  diagnostic run (slice or SC_NO_STATS): no stat-sheet row")
        return
    out = path("stats/runs.jsonl")
    out.parent.mkdir(exist_ok=True)
    with out.open("a") as f:
        f.write(json.dumps(row) + "\n")
    print("  logged to stats/runs.jsonl. Update the sheet: python tools/stats.py")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--reference", action="store_true", help="grade the reference solutions")
    ap.add_argument("--list", action="store_true", help="show task counts by status")
    ap.add_argument("--model", default="7b")
    ap.add_argument("--stream", action="store_true", help="use router + library")
    ap.add_argument("--only", help="comma-separated task ids (prefix match)")
    ap.add_argument("--topic", choices=["typescript", "react", "node"])
    ap.add_argument("--label", help="what changed, e.g. 'baseline' (goes on the stat sheet)")
    ap.add_argument("--model-file", default="", help="GGUF file name, e.g. coder-7b-q4_k_m.gguf")
    ap.add_argument("--tdd", action="store_true", help="blind TDD: 4 candidates + self-tests, pick the best")
    ap.add_argument("--tdd-repair", action="store_true", help="--tdd plus one repair turn on the pick")
    ap.add_argument("--tdd-k", type=int, default=4, help="--tdd: candidates per task (cand0 temp 0, rest temp 0.7 + seeds)")
    ap.add_argument("--tdd-ljf", action="store_true", help="--tdd: longest-job-first: suites pinned to slots 0,1, candidates through a slot queue on slots 2..np-1")
    ap.add_argument("--tdd-np", type=int, default=4, help="--tdd-ljf: the server's -np (slot count)")
    ap.add_argument("--tdd-fast", action="store_true", help="--tdd: candidates use fence prefill + stop + 1536-token cap + 'No JSDoc comments.'")
    ap.add_argument("--tdd-filter", action="store_true", help="--tdd: drop tsc-error/missing-export/bad-import candidates first")
    ap.add_argument("--brains", choices=["auto", "ts", "react", "node", "general"],
                    help="domain router + warm KV brains (needs a -np 1 server with --slot-save-path)")
    ap.add_argument("--brain-warm", choices=["restore", "pin"], default="restore",
                    help="--brains: restore = -np 1 + slot save/restore (--slot-save-path); pin = one slot per domain (-np 4)")
    ap.add_argument("--arch", choices=["think", "inspect", "diff", "think-inspect"], help="night 4 accuracy architectures (src/moonshot.py)")
    ap.add_argument("--budget", type=int, default=512, help="--arch think: thinking token budget")
    ap.add_argument("--think-sampling", choices=["greedy", "card"], default="greedy",
                    help="sampling for thinking turns: greedy = temp 0; card = temp 1.0, top_p 0.95, top_k 64, seed 1")
    ap.add_argument("--abort-slow", type=float, default=0, help="stop (no stats row) if the first 5 tasks average more than this many seconds")
    ap.add_argument("--mode", choices=["cond-think768", "hazard-probe"],
                    help="cond-think768: plain draft; one think768 repair only if tsc fails (src/cond.py). "
                         "hazard-probe: plain draft + gated hazard probes and one monotone repair (src/hazard.py)")
    ap.add_argument("--slice", type=int, default=0, help="run a deterministic stratified sample of N tasks (no stat-sheet row unless --log-slice)")
    ap.add_argument("--log-slice", action="store_true", help="--slice: append the row to stats/runs.jsonl, marked with \"slice\": N")
    ap.add_argument("--require-backend", choices=["rocm", "vulkan"], help="abort unless the running llama-server uses this backend")
    ap.add_argument("--summary-json", help="also write the summary row to this file")
    a = ap.parse_args(argv)
    if a.mode and (a.tdd or a.tdd_repair or a.stream or a.brains or a.arch):
        ap.error("--mode cannot be combined with --tdd, --stream, --brains or --arch")
    a.tdd = a.tdd or a.tdd_repair
    if a.brains and (a.tdd or a.stream):
        ap.error("--brains cannot be combined with --tdd or --stream")
    if a.tdd and a.stream:
        ap.error("--tdd and --stream cannot be combined")
    if a.arch and (a.tdd or a.stream or a.brains):
        ap.error("--arch cannot be combined with --tdd, --stream or --brains")

    all_tasks = load_tasks()
    if a.list:
        print(Counter((t["topic"], t["status"]) for t in all_tasks))
        return
    if not (KIT / "node_modules").exists():
        sys.exit("Run once first:  cd evalkit && npm install")
    if not a.reference and not a.label:
        ap.error("--label is required so every run lands on the stat sheet (use 'baseline' first)")

    tasks = [t for t in all_tasks if t["status"] == "ready"]
    if a.topic:
        tasks = [t for t in tasks if t["topic"] == a.topic]
    if a.only:
        keys = a.only.split(",")
        tasks = [t for t in tasks if any(t["id"].startswith(k) for k in keys)]
    if a.slice:
        tasks = stratified_slice(tasks, a.slice)
    print(f"{len(tasks)} ready tasks ({sum(t['status'] != 'ready' for t in all_tasks)} still todo)\n")

    a.backend_info = None
    if not a.reference:
        from . import backend
        llm.require_up(a.model)
        a.backend_info = backend.info(a.model)
        print("server: " + json.dumps(a.backend_info))
        if a.require_backend and a.backend_info["backend"] != a.require_backend:
            sys.exit(f"backend check failed: need {a.require_backend}, server is {a.backend_info['backend']}; nothing logged")

    if (a.tdd or a.arch or a.mode) and not a.reference:
        from . import telemetry
        print(telemetry.get().describe() + "\n")
    results, warm_info = [], {}
    partial = os.environ.get("SC_PARTIAL")  # long runs: each result is appended here; a restarted run reuses them
    done = ({r["id"]: r for r in map(json.loads, Path(partial).read_text().splitlines())}
            if partial and not a.reference and Path(partial).exists() else {})
    for t in tasks:
        if t["id"] in done:
            results.append(done[t["id"]])
            continue
        info = {}
        if not a.reference:
            llm.require_up(a.model)  # server gone (e.g. killed at its memory cap) -> stop, log nothing
        t_task = time.time()
        if a.reference:
            ref = next(task_dir(t).glob("reference.*"))
            code = ref.read_text()
        elif a.tdd:
            from . import tdd
            code, info = tdd.solve(t, a)
        elif a.arch:
            from . import moonshot
            code, info = moonshot.solve(t, a)
        elif a.mode:
            from . import cond, hazard
            with freeze.sealed():
                code, info = (hazard if a.mode == "hazard-probe" else cond).solve(t, a)
        else:
            from . import pipeline, runmetrics, telemetry
            telemetry.get()
            prompt = build_prompt(t)
            chat_kw, pre_ms = {}, 0.0
            if a.brains:  # route on the user's text, restore that domain's warm KV into slot 0, same user message
                from . import brains, router
                if not warm_info:
                    router.predict("warm up the CPU classifier")
                    warm = brains.warm_pinned if a.brain_warm == "pin" else brains.warm
                    warm_info.update(warm(a.model, SYSTEM))
                    print("brains warmed: " + json.dumps(warm_info))
                r = router.route_domain(brains.user_text(t), a.brains)
                pin = a.brain_warm == "pin"
                restore_ms = 0.0 if pin else brains.restore(a.model, r["domain"])
                msgs = [{"role": "system", "content": brains.system_for(r["domain"], SYSTEM)},
                        {"role": "user", "content": prompt}]
                chat_kw = dict(id_slot=brains.slot_of(r["domain"]) if pin else 0, lora=brains.lora_for(r["domain"]))
                pre_ms = r["ms"] + restore_ms
                info.update(route=r["domain"], route_ms=r["ms"], restore_ms=restore_ms)
            elif a.stream:
                msgs, route, _ = pipeline.build_messages(prompt, system=SYSTEM)
                info["route"] = route["pack"]
            else:
                msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]
            with freeze.sealed():
                out = llm.chat(a.model, msgs, max_tokens=2048, temperature=0, **chat_kw)  # greedy: repeatable runs
            info.update(seconds=round(out["seconds"] + pre_ms / 1000, 2), tokens_per_sec=out["tokens_per_sec"])
            outs, metas = [out], [runmetrics.call(out, pre_ms)]
            code = extract_code(out["text"])
            if cfg()["eval"].get("repair_retry", False):
                t_c = time.time()
                with freeze.sealed():
                    errors = compile_alone(t, code)
                info["t_tsc_repair"] = round(time.time() - t_c, 2)
                if cfg()["eval"].get("export_check", False):  # names come from the prompt text only
                    missing = "\n".join(f"Missing required export: {n}" for n in missing_exports(t, code))
                    errors = "\n".join(x for x in (missing, errors) if x)
                    info["missing_exports_found"] = bool(missing)
                if errors:  # one retry; the model sees compiler output / missing names only, never the tests
                    lang = "tsx" if t["topic"] == "react" else "ts"
                    msgs = msgs + [{"role": "assistant", "content": out["text"]},
                                   {"role": "user", "content": "Checking your module (strict TypeScript) found:\n"
                                    f"```\n{errors}\n```\nFix these errors. Reply with the full corrected "
                                    f"module in one ```{lang} code block."}]
                    with freeze.sealed():
                        out2 = llm.chat(a.model, msgs, max_tokens=2048, temperature=0, **chat_kw)
                    code = extract_code(out2["text"])
                    info["seconds"] = round(info["seconds"] + out2["seconds"], 2)
                    info["repaired"] = True
                    outs.append(out2)
                    metas.append(runmetrics.call(out2))
            info.update(runmetrics.task(outs, metas))
            info["llm_s"] = sum(o["seconds"] for o in outs)
            info["code"] = code
            if info.get("vram_mb") is None:
                info["vram_mb"] = vram_used_mb()
        gen_wall = time.time() - t_task
        t_g = time.time()
        ok, err, cat = run_tests_cat(t, code)
        if not a.reference:
            info.update(timing(info, gen_wall, time.time() - t_g))
        if a.mode and not a.reference:
            (hazard if a.mode == "hazard-probe" else cond).grade_draft(t, info, ok, code)  # reporting only, not counted in harness_s
        if a.tdd and not a.reference:
            tdd.add_miss_reason(info, ok)
        if a.arch and not a.reference:
            moonshot.grade_stages(t, info, ok, code)  # reporting only: the final answer is already fixed
        if not a.reference and not a.tdd and not a.arch and not a.mode:  # a repaired task had compiler errors, so its first answer could not pass
            info["first_pass"] = ok and not info.get("repaired")
        results.append(dict(id=t["id"], topic=t["topic"], difficulty=t["difficulty"], passed=ok, error=err,
                            category=cat, **info))
        if partial and not a.reference:
            with open(partial, "a") as f:
                f.write(json.dumps(results[-1]) + "\n")
        print(f"{'PASS' if ok else 'FAIL'}  {t['id']:<46} {info.get('seconds', 0):6.1f}s {err}")
        if a.abort_slow and len(results) == 5 and sum(r["seconds"] for r in results) / 5 > a.abort_slow:
            sys.exit(f"ARM ABORTED: first 5 tasks average {sum(r['seconds'] for r in results) / 5:.1f}s > {a.abort_slow}s")

    n = len(results)
    if not n:
        return
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{n} passed ({passed / n:.0%})")
    for key in ("easy", "hard", "typescript", "react", "node"):
        sub = [r for r in results if key in (r["difficulty"], r["topic"])]
        if sub:
            print(f"  {key:<10} {sum(r['passed'] for r in sub)}/{len(sub)}")
    cats = Counter(r["category"] for r in results if r["category"])
    if cats:
        print("  failures: " + ", ".join(f"{k} {v}" for k, v in sorted(cats.items())))
    if not a.reference:
        print(f"  avg time: {sum(r['seconds'] for r in results) / n:.1f}s")
        if a.tdd:
            avg = lambda key: sum(r.get(key) or 0 for r in results) / n  # noqa: E731
            print("  tdd time/task: " + " ".join(f"{k[2:]} {avg(k):.1f}s" for k in ("t_llm", "t_tsc", "t_vitest", "t_other"))
                  + f"; candidates capped {sum(r.get('n_capped') or 0 for r in results)}")
            print(f"  apples-to-apples: LLM-only {avg('t_llm'):.1f}s/task (14B plain baseline 15.2s is LLM-only) | "
                  f"total wall {sum(r['seconds'] for r in results) / n:.1f}s/task incl. tsc+vitest")
        out_dir = path("results")
        out_dir.mkdir(exist_ok=True)
        name = f"{time.strftime('%Y%m%d-%H%M')}_{a.model}{'_stream' if a.stream else ''}{'_tdd' if a.tdd else ''}{'_' + a.arch if a.arch else ''}{'_' + a.mode if a.mode else ''}.jsonl"
        (out_dir / name).write_text("\n".join(json.dumps(r) for r in results))
        print(f"  saved results/{name}")
        extra = None
        if a.tdd:
            extra = {"tdd": tdd.summarize(results)}
            print("  tdd: " + json.dumps(extra["tdd"]))
        else:
            from . import runmetrics
            extra = {"speed": runmetrics.summarize(results)}
            if a.arch:
                from . import moonshot
                extra["arch"] = moonshot.summarize(results)
                print("  arch: " + json.dumps(extra["arch"]))
            if a.mode:
                from . import cond, hazard
                extra["arch"] = (hazard if a.mode == "hazard-probe" else cond).summarize(results)
                print("  arch: " + json.dumps(extra["arch"]))
            if a.brains:
                extra["brains"] = dict(warm=warm_info, restore_ms_mean=round(sum(r["restore_ms"] for r in results) / n, 1),
                                       routes=dict(Counter(r["route"] for r in results)))
            print("  speed: " + json.dumps(extra["speed"]))
        record_run(a, results, name, extra, append=not ((a.slice and not a.log_slice) or os.environ.get("SC_NO_STATS")))
    elif passed != n:
        sys.exit(1)


if __name__ == "__main__":
    from .guard import ensure_capped
    ensure_capped()  # memory lockdown: run inside streamcoder.slice
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # cancel: let _run's cleanup kill tsc/vitest groups
    sys.exit(main())
