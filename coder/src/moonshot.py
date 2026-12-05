"""Night 4 accuracy architectures on top of the plain pipeline (SYSTEM + build_prompt, one compile-error retry).

  think    Gemma native thinking under a token budget (thought text is never put back into the history)
  inspect  plain draft, then an assertion-free runtime probe (written from the task text only) is run against it and the
           model audits its own observed behaviour: "LGTM" or a corrected module (accepted only if it compiles)
  diff     plain draft + thinking draft, the same probe on both; identical clean output -> thinking draft, else one
           synthesis turn that picks or splices

Prompts only ever see the task text, compiler output and what the model's own probe printed. Hidden tests are not read here;
src/eval.py grades the final module (and, for reporting only, the earlier drafts) after solve() has returned.
"""
import json
import re
import shutil
import subprocess
import time

from . import llm, runmetrics
from .eval import KIT, SYSTEM, _run, _write_tsconfig, build_prompt, compile_alone, ext, extract_code, required_exports, run_tests_cat
from .tdd import _clean_body, is_type_only, sol_names

THINK_MSG = "\n\n(Thinking budget used up. I will now write the final answer.)\n"
INSPECT_BUDGET, DIFF_BUDGET = 512, 768
PROBE_WATCHDOG = 8        # seconds for the whole vitest process (~1-2 s start-up + 5 s of probes); each probe has 2 s inside it
ANSWER_TOKENS = 2048      # same cap as the plain pipeline; a thinking budget is added on top
REWRITE_TOKENS = 3072     # inspect / synthesis turns rewrite a whole module after thinking
SAMPLING = {"greedy": dict(temperature=0), "card": dict(temperature=1.0, seed=1, extra=dict(top_p=0.95, top_k=64))}


def _lang(t) -> str:
    return "tsx" if t["topic"] == "react" else "ts"


def strip_thought(text: str) -> str:
    """Safety net: the server returns reasoning separately; never let a thought block into code or history."""
    text = re.sub(r"<\|channel>thought.*?<channel\|>", "", text, flags=re.S)
    return re.sub(r"<\|channel>thought.*\Z", "", text, flags=re.S)


def ask(model: str, msgs: list, kind: str, budget: int = 0, sampling: str = "greedy", max_tokens: int = ANSWER_TOKENS):
    """One request. budget > 0: native thinking with that token budget (model key '<model>-think')."""
    key, kw = model, dict(temperature=0)
    if budget:
        key = f"{model}-think"
        s = SAMPLING[sampling]
        kw = {k: v for k, v in s.items() if k != "extra"}
        kw["extra"] = dict(s.get("extra", {}), reasoning_budget_tokens=budget, reasoning_budget_message=THINK_MSG)
        max_tokens += budget + 64
    out = llm.chat(key, msgs, max_tokens=max_tokens, **kw)
    meta = runmetrics.call(out)
    meta.update(kind=kind, think_tokens=llm.count_tokens(key, out.get("reasoning") or ""))
    out["text"] = strip_thought(out["text"])
    return out, meta


def draft(t, model: str, budget: int = 0, sampling: str = "greedy") -> dict:
    """The plain pipeline: one answer, one retry on compiler errors. Returns code, answer text, remaining errors, calls."""
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(t)}]
    t0 = time.time()
    out, meta = ask(model, msgs, "draft", budget, sampling)
    outs, calls = [out], [meta]
    code = extract_code(out["text"])
    errors = compile_alone(t, code)
    repaired = False
    if errors:
        msgs2 = msgs + [{"role": "assistant", "content": out["text"]},
                        {"role": "user", "content": "Checking your module (strict TypeScript) found:\n"
                         f"```\n{errors}\n```\nFix these errors. Reply with the full corrected "
                         f"module in one ```{_lang(t)} code block."}]
        out, meta = ask(model, msgs2, "retry", budget, sampling)
        outs.append(out)
        calls.append(meta)
        code, repaired = extract_code(out["text"]), True
        errors = compile_alone(t, code)
    return dict(code=code, answer=out["text"], errors=errors, repaired=repaired, outs=outs, calls=calls,
                wall=round(time.time() - t0, 2), llm_s=round(sum(c["secs"] for c in calls), 2))


# ---------------------------------------------------------------- probes (assertion-free)

PROBE_SYSTEM = ("You write short runtime probes for a TypeScript module: snippets that call it with tricky inputs and record "
                "what actually happens. You do NOT implement the module and you do NOT write expected values or assertions.")


def probe_messages(t) -> list:
    names = required_exports(t)
    rules = [
        "No imports, no assertions, no expected values, never call `expect`.",
        'Each probe is `probe("short description", async () => { ... });`. `probe`, `log` and `attempt` are already defined.',
        '`log("label", value)` records a value. `await attempt("label", () => ...)` records the result of a call, or the error '
        "it throws (use it for invalid input). Only what you log is seen, so log every result and side effect that matters.",
        "Each probe must finish within 2 seconds. For timers use `vi.useFakeTimers()` and `await vi.advanceTimersByTimeAsync(ms)`; "
        "never wait on long real delays.",
        (f"Already imported from the module under test: {', '.join(names)}." if names else
         "The module under test is imported as `S` (`import * as S`); call it as `S.name`."),
    ]
    if t["topic"] == "react":
        rules += ["Already imported: React, render, renderHook, screen, fireEvent, cleanup, act, waitFor, within "
                  "(testing-library) and vi (vitest).",
                  "Render with props taken from the task, perform 2-3 user interactions per probe with `fireEvent`, and call "
                  '`log("dom", snap())` after the important steps (`snap()` returns the page HTML). Also log callback calls. '
                  "Query with `screen.getByRole` or text from the task; never invent test ids or class names. "
                  "Test hooks only through `renderHook`."]
    elif t["topic"] == "node":
        rules += ["Already imported: vi (vitest), fs (promise API plus the sync calls), path, os, http, EventEmitter, "
                  "Readable, Writable, PassThrough, Transform.",
                  'For files create a fresh folder inside each probe: `const dir = await fs.mkdtemp(path.join(os.tmpdir(), "pr-"))`, '
                  "and read files and folders back to log what was really written."]
    else:
        rules.append("Already imported: vi (vitest).")
    user = (f"TASK (context only; do NOT implement it):\n\n{build_prompt(t)}\n\n---\n"
            "Write 4-6 probes that exercise the module on tricky edge cases taken from the requirements: normal use, "
            "boundaries, empty and invalid input, repeated or overlapping calls, failures, cancellation and cleanup, "
            "whichever apply.\nRules:\n" + "\n".join(f"- {r}" for r in rules) +
            "\n\nReply with ONE ```ts code block containing only the `probe(...)` calls (plus small helpers if needed).")
    return [{"role": "system", "content": PROBE_SYSTEM}, {"role": "user", "content": user}]


def make_probe(t, model: str) -> dict:
    out, meta = ask(model, probe_messages(t), "probe", max_tokens=1500)
    body = _clean_body(out["text"]) if "```" in out["text"] else ""
    return dict(body=body.strip(), out=out, meta=meta)


def fix_probe(t, model: str, body: str, error: str) -> dict:
    """One retry when the probe file itself does not parse / load."""
    msgs = probe_messages(t) + [
        {"role": "assistant", "content": f"```ts\n{body}\n```"},
        {"role": "user", "content": f"That probe file did not load:\n```\n{error[:600]}\n```\nReply with the corrected "
         "```ts code block containing only the probe(...) calls."}]
    out, meta = ask(model, msgs, "probe-fix", max_tokens=1500)
    new = _clean_body(out["text"]) if "```" in out["text"] else ""
    return dict(body=new.strip(), out=out, meta=meta)


def probed(t, model: str, probe: dict, drafts: list):
    """Run one probe file against each draft; if the file itself is broken, fix it once. -> (probe, results, fix or None)"""
    res = [run_probe(t, d["code"], probe["body"], f"d{i}") for i, d in enumerate(drafts)]
    bad = next((r for r in res if r.get("probe_fault")), None)
    if not bad:
        return probe, res, None
    fix = fix_probe(t, model, probe["body"], bad["load_error"])
    if fix["body"]:
        again = [run_probe(t, d["code"], fix["body"], f"f{i}") for i, d in enumerate(drafts)]
        if not all(r.get("probe_fault") for r in again):
            first = sum(r["wall"] for r in res)
            again[0]["wall"] = round(again[0]["wall"] + first, 2)
            return dict(probe, body=fix["body"]), again, fix
    return probe, res, fix


_RUNTIME = r"""
const __st = setTimeout, __ct = clearTimeout;
let __cur: any[] = [];
function __node(n: any): string {   // a DOM node is shown as its tag, behaviour-relevant attributes and text, never React internals
  if (!n.tagName) return String(n.textContent ?? "").slice(0, 80);
  const tag = n.tagName.toLowerCase();
  const at = Array.from(n.attributes as any).filter((a: any) => /^(role|aria-|tabindex|disabled|checked|value|type|name|href)/.test(a.name)).map((a: any) => ` ${a.name}="${a.value}"`).join("");
  return `<${tag}${at}>${String(n.textContent ?? "").replace(/\s+/g, " ").slice(0, 80)}</${tag}>`;
}
function __stable(v: any, seen: any[] = []): any {
  if (v === undefined) return "__undefined";
  if (typeof v === "function") return "__function";
  if (typeof v === "bigint" || typeof v === "symbol") return String(v);
  if (typeof v === "number") return Number.isFinite(v) ? v : String(v);
  if (v === null || typeof v !== "object") return v;
  if (typeof Node !== "undefined" && v instanceof Node) return __node(v);
  if ((typeof NodeList !== "undefined" && v instanceof NodeList) || (typeof HTMLCollection !== "undefined" && v instanceof HTMLCollection)) return Array.from(v as any).slice(0, 30).map((x: any) => __node(x));
  if (seen.includes(v)) return "__cycle";
  seen = [...seen, v];
  if (v instanceof Date) return { __date: isNaN(+v) ? "invalid" : v.toISOString() };
  if (v instanceof Error) return { __error: v.constructor.name, message: v.message };
  if (v instanceof Map) return { __map: [...v.entries()].map(([k, x]) => [__stable(k, seen), __stable(x, seen)]) };
  if (v instanceof Set) return { __set: [...v.values()].map((x) => __stable(x, seen)) };
  if (typeof Buffer !== "undefined" && Buffer.isBuffer(v)) return { __buffer: v.toString("utf8").slice(0, 200), bytes: v.length };
  if (Array.isArray(v)) return v.slice(0, 60).map((x) => __stable(x, seen));
  const o: Record<string, any> = {};
  if (seen.length > 8) return "__deep";
  for (const k of Object.keys(v).filter((k) => !k.startsWith("__react") && !k.startsWith("_debug")).sort().slice(0, 60)) o[k] = __stable(v[k], seen);
  return o;
}
const __ser = (v: any): string => { try { return String(JSON.stringify(__stable(v))).slice(0, 2000); } catch { return "[unserializable]"; } };
const __push = (x: any) => { if (__cur.length < 40) __cur.push(x); };
const __err = (e: any) => ({ name: String(e?.constructor?.name ?? typeof e), msg: String(e?.message ?? e).slice(0, 300) });
function log(label: any, ...vals: any[]) { __push({ k: "log", label: String(label), v: vals.length ? __ser(vals.length === 1 ? vals[0] : vals) : "" }); }
async function attempt(label: any, fn: () => any) { const n = __cur.length; try { const r = await fn(); if (r !== undefined || __cur.length === n) log(label, r); } catch (e: any) { __push({ k: "threw", label: String(label), ...__err(e) }); } }
function snap(): string {
  if (typeof document === "undefined") return "";
  const b = document.body.cloneNode(true) as any;
  const sel = "input,textarea,select", live = document.body.querySelectorAll(sel) as any;
  b.querySelectorAll(sel).forEach((n: any, i: number) => { n.setAttribute("value", String(live[i]?.value ?? "")); if (live[i]?.checked) n.setAttribute("checked", ""); });
  b.querySelectorAll("style,script,svg").forEach((n: any) => n.remove());
  b.querySelectorAll("*").forEach((n: any) => { n.removeAttribute("style"); n.removeAttribute("class"); });
  return b.innerHTML.replace(/\s+/g, " ").slice(0, 1500);
}
for (const m of ["log", "info", "warn", "error", "debug"]) (console as any)[m] = (...a: any[]) => __push({ k: "console." + m, v: a.map((x) => (typeof x === "string" ? x : __ser(x))).join(" ").slice(0, 300) });
try { process.on("unhandledRejection", (e: any) => __push({ k: "unhandled", ...__err(e) })); } catch {}
function probe(name: string, fn: () => any) {
  test(String(name), async () => {
    const mine: any[] = []; __cur = mine;
    __af(__OUT, JSON.stringify({ e: "start", name: String(name) }) + "\n");
    let timer: any;
    try {
      const r = await Promise.race([Promise.resolve().then(fn), new Promise((_, rej) => { timer = __st(() => rej(new Error("probe did not finish within 2000 ms")), 2000); })]);
      if (r !== undefined) log("returned", r);
    } catch (e: any) { mine.push({ k: "error", ...__err(e) }); }
    finally { __ct(timer); await new Promise((res) => __st(res, 20)); __af(__OUT, JSON.stringify({ e: "end", name: String(name), lines: mine }) + "\n"); }
  }, 4000);
}
"""
_HEAD_NAMES = {"React", "render", "renderHook", "screen", "fireEvent", "cleanup", "act", "waitFor", "within", "test", "it",
               "vi", "afterEach", "describe", "fs", "fsBase", "path", "os", "http", "EventEmitter", "Readable", "Writable",
               "PassThrough", "Transform", "S", "probe", "log", "attempt", "snap"}


def exported_names(code: str) -> list:
    names = re.findall(r"^[ \t]*export\s+(?:declare\s+)?(?:async\s+)?(?:abstract\s+)?(?:function\*?|const|let|var|class|enum)\s+"
                       r"([A-Za-z_$][\w$]*)", code, re.M)
    for grp in re.findall(r"^[ \t]*export\s*\{([^}]*)\}", code, re.M):
        names += [p.split(" as ")[-1].strip() for p in grp.split(",") if p.strip() and not p.strip().startswith("type ")]
    return names


def probe_file(t, body: str, out_path: str, names: list) -> str:
    react = t["topic"] == "react"
    lines = ["// @vitest-environment jsdom"] if react else []
    if react:
        lines += ['import React from "react";',
                  'import { render, renderHook, screen, fireEvent, cleanup, act, waitFor, within } from "@testing-library/react";']
    lines.append('import { test, it, vi, afterEach, describe } from "vitest";')
    if t["topic"] == "node":
        lines += ['import fsBase from "node:fs";', 'const fs: any = { ...fsBase, ...fsBase.promises, promises: fsBase.promises };',
                  'import path from "node:path";', 'import os from "node:os";', 'import http from "node:http";',
                  'import { EventEmitter } from "node:events";',
                  'import { Readable, Writable, PassThrough, Transform } from "node:stream";']
    lines.append('import { appendFileSync as __af } from "node:fs";')
    lines.append('import * as S from "./solution";')
    imported = set(re.findall(r"^import\s*\{([^}]*)\}", body, re.M))
    taken = _HEAD_NAMES | {n.split(" as ")[-1].strip() for g in imported for n in g.split(",")}
    declared = set(re.findall(r"^(?:export\s+)?(?:async\s+)?(?:function|const|let|var|class)\s+([A-Za-z_$][\w$]*)", body, re.M))
    use = [n for n in dict.fromkeys(names) if n and n not in taken and n not in declared and re.fullmatch(r"[A-Za-z_$][\w$]*", n)
           and n != "default"]
    if use:
        lines.append(f"const {{ {', '.join(use)} }} = S as any;")
    lines.append("afterEach(() => { " + ("cleanup(); " if react else "") + "vi.useRealTimers(); });")
    lines.append(f"const __OUT = {json.dumps(out_path)};")
    return "\n".join(lines) + "\n" + _RUNTIME + "\n" + body + "\n"


def run_probe(t, code: str, body: str, tag: str) -> dict:
    """Run the probe file against one module. {probes: [{name, finished, lines}], load_error, wall}"""
    t0 = time.time()
    if not body:
        return dict(probes=[], load_error="no probe code was produced", wall=0.0)
    run = KIT / ".runs" / f"probe--{t['id']}--{tag}"     # "probe--" prefix: hidden grading's `.runs/<id>` filter cannot match
    shutil.rmtree(run, ignore_errors=True)
    run.mkdir(parents=True)
    try:
        out = run / "out.jsonl"
        (run / f"solution{ext(t)}").write_text(code)
        names = required_exports(t) + sol_names(body) + exported_names(code)
        (run / f"probes.test{ext(t)}").write_text(probe_file(t, body, str(out), names))
        _write_tsconfig(t, run)
        text, killed = "", False
        try:
            p = _run([str(KIT / "node_modules" / ".bin" / "vitest"), "run", f".runs/{run.name}", "--reporter=dot"], PROBE_WATCHDOG)
            text = p.stdout + p.stderr
        except subprocess.TimeoutExpired:
            killed = True
        probes = []
        for line in (out.read_text().splitlines() if out.exists() else []):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r["e"] == "start":
                probes.append(dict(name=r["name"], finished=False, lines=[]))
            else:
                p_ = next((x for x in reversed(probes) if x["name"] == r["name"] and not x["finished"]), None)
                if p_:
                    p_.update(finished=True, lines=r["lines"])
        err, fault = None, False
        if not probes:
            clean = re.sub(r"\x1b\[[0-9;]*m", "", text).replace(str(run) + "/", "").replace(f".runs/{run.name}/", "")
            hits = [l.strip()[:200] for l in clean.splitlines() if re.search(r"Error\b|error TS|Cannot |Unexpected|Expected", l)]
            err = "watchdog: nothing ran before the time limit (hang at import time?)" if killed else \
                  ("\n".join(list(dict.fromkeys(hits))[:6]) or "no probe ran")
            fault = not killed and not re.search(r"solution\.tsx?:\d+:\d+: ERROR", clean)   # not the module's own syntax
        raw = json.dumps(probes).replace(str(run) + "/", "").replace(f".runs/{run.name}/", "")
        return dict(probes=json.loads(raw), load_error=err, probe_fault=fault, wall=round(time.time() - t0, 2))
    finally:
        shutil.rmtree(run, ignore_errors=True)


def _show(v: str) -> str:
    try:
        d = json.loads(v)
    except ValueError:
        return v
    return d if isinstance(d, str) and d.startswith("<") else v


def render_probe(p: dict, cap: int = 900) -> str:
    out = []
    if not p["finished"]:
        out.append("  DID NOT FINISH (hung or endless loop)")
    for l in p["lines"]:
        k = l["k"]
        if k == "log":
            out.append(f"  {l['label']}: {_show(l['v'])}")
        elif k == "threw":
            out.append(f"  {l['label']}: threw {l['name']}: {l['msg']}")
        elif k == "error":
            out.append(f"  UNCAUGHT {l['name']}: {l['msg']}")
        elif k == "unhandled":
            out.append(f"  UNHANDLED REJECTION {l['name']}: {l['msg']}")
        else:
            out.append(f"  [{k}] {l['v']}")
    s = "\n".join(out) or "  (nothing logged)"
    return s if len(s) <= cap else s[:cap] + " ...[cut]"


def render(res: dict, cap: int = 3600) -> str:
    if res["load_error"]:
        return "The probe file could not run against this module:\n" + res["load_error"]
    per = max(350, min(1200, cap // max(1, len(res["probes"]))))
    return "\n".join(f"probe {i}: {p['name']}\n{render_probe(p, per)}" for i, p in enumerate(res["probes"], 1))[:cap + 600]


_VOLATILE = [(r"/tmp/[^\"\\\s,:')\]]+", "/tmp/*"), (r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z", "<date>"),
             (r"\b1[6-9]\d{11}(?:\.\d+)?\b", "<ms>"),
             (r"\s(?:id|for|data-[\w-]+|aria-(?:controls|labelledby|describedby|activedescendant|owns))=\\?\"[^\"\\]*\\?\"", "")]


def _norm(v: str) -> str:
    for pat, rep in _VOLATILE:
        v = re.sub(pat, rep, v)
    return v


def behaviour(p: dict) -> list:
    """What counts when two modules are compared: logged values and error classes (not messages or console noise)."""
    out = [] if p["finished"] else [("unfinished",)]
    for l in p["lines"]:
        if l["k"] == "log":
            out.append(("log", l["label"], _norm(l["v"])))
        elif l["k"] in ("threw", "error", "unhandled"):
            out.append((l["k"], l.get("label", ""), l["name"]))
    return out


def clean_run(res: dict) -> bool:
    return (not res["load_error"] and any(p["lines"] for p in res["probes"])
            and all(p["finished"] and not any(l["k"] in ("error", "unhandled") for l in p["lines"]) for p in res["probes"]))


def agree(a: dict, b: dict) -> bool:
    return (clean_run(a) and clean_run(b) and len(a["probes"]) == len(b["probes"])
            and all(behaviour(x) == behaviour(y) for x, y in zip(a["probes"], b["probes"])))


# ---------------------------------------------------------------- inspect (run, look, repair)

def compile_fix(t, model: str, msgs: list, reply: str, errors: str):
    """The pipeline's usual single compile-error retry, applied to a rewritten module (no thinking). -> (code or '', out, meta)"""
    msgs = msgs + [{"role": "assistant", "content": reply},
                   {"role": "user", "content": "Checking your module (strict TypeScript) found:\n"
                    f"```\n{errors}\n```\nFix these errors. Reply with the full corrected module in one ```{_lang(t)} code block."}]
    out, meta = ask(model, msgs, "rewrite-retry", max_tokens=REWRITE_TOKENS)
    code = extract_code(out["text"]) if "```" in out["text"] else ""
    if not code or out["finish_reason"] == "length" or compile_alone(t, code):
        code = ""
    return code, out, meta

def _full_module(reply: str, ref: str) -> str:
    """The corrected module in a reply, or '' (short snippets quoted next to LGTM do not count)."""
    blocks = re.findall(r"```(?:tsx?|typescript|jsx?|javascript)?[^\n]*\n(.*?)```", reply, re.S)
    full = [b for b in blocks if re.search(r"^\s*export\b", b, re.M) and len(b) > 0.4 * len(ref)]
    return max(full, key=len) if full else ""


def inspect(t, model: str, d: dict, probe: dict, res: dict, sampling: str) -> dict:
    t0 = time.time()
    state = ("The module compiles under strict TypeScript." if not d["errors"] else
             f"The module still has these compiler errors:\n```\n{d['errors']}\n```")
    user = (f"{state} I ran the probe code below against it. The probes carry no expected values: they only show what the "
            f"module actually does (and a probe can itself be wrong).\n\nProbe code:\n```ts\n{probe['body']}\n```\n"
            f"Observed output:\n```\n{render(res)}\n```\n"
            "Audit every requirement of the task, one by one, against this observed behaviour and the code. If every "
            "requirement is met, reply with exactly LGTM and nothing else. Otherwise reply with the full corrected module "
            f"in one ```{_lang(t)} code block.")
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(t)},
            {"role": "assistant", "content": d["answer"]}, {"role": "user", "content": user}]
    out, meta = ask(model, msgs, "inspect", INSPECT_BUDGET, sampling, max_tokens=REWRITE_TOKENS)
    new = _full_module(out["text"], d["code"])
    code, verdict, outs, calls = d["code"], "unclear", [out], [meta]
    if new and out["finish_reason"] != "length":
        errors = ""
        if re.sub(r"\s+", "", new) == re.sub(r"\s+", "", d["code"]):
            verdict = "lgtm"
        else:
            errors = compile_alone(t, new)
            if errors:                     # never accept a repair that breaks compilation; one chance to fix it
                fixed, out2, meta2 = compile_fix(t, model, msgs, out["text"], errors)
                outs.append(out2)
                calls.append(meta2)
                new, errors = fixed, "" if fixed else errors
            code, verdict = (new, "repaired") if not errors else (d["code"], "rejected")
    elif new:
        verdict = "rejected"
    elif re.search(r"\bLGTM\b", out["text"]):
        verdict = "lgtm"
    return dict(code=code, verdict=verdict, outs=outs, calls=calls, reply=out["text"], wall=round(time.time() - t0, 2))


# ---------------------------------------------------------------- differential probing + synthesis

def _both(a: dict, b: dict) -> str:
    if a["load_error"] or b["load_error"] or len(a["probes"]) != len(b["probes"]):
        return f"=== Candidate A ===\n{render(a, 1800)}\n=== Candidate B ===\n{render(b, 1800)}"
    n = max(1, len(a["probes"]))
    per = max(300, min(900, 3000 // n))
    rows = []
    for i, (x, y) in enumerate(zip(a["probes"], b["probes"]), 1):
        if behaviour(x) == behaviour(y):
            rows.append(f"probe {i}: {x['name']}  [A and B behave the same]\n{render_probe(x, per // 2)}")
        else:
            rows.append(f"probe {i}: {x['name']}  [A and B DIFFER]\n A:\n{render_probe(x, per)}\n B:\n{render_probe(y, per)}")
    return "\n".join(rows)[:5000]


def fallback(d1: dict, d2: dict) -> dict:
    """Thinking draft unless only the plain one compiles."""
    return d1 if d2["errors"] and not d1["errors"] else d2


def synthesize(t, model: str, d1: dict, d2: dict, probe: dict, r1: dict, r2: dict, sampling: str) -> dict:
    t0 = time.time()
    lang = _lang(t)
    note = "".join(f"\nCandidate {n} has compiler errors:\n```\n{d['errors'][:600]}\n```\n" for n, d in (("A", d1), ("B", d2)) if d["errors"])
    user = (f"{build_prompt(t)}\n\n---\nTwo candidate modules were written for this task. The same probe code was run against "
            "both. The probes carry no expected values (and a probe can itself be wrong).\n\n"
            f"Candidate A:\n```{lang}\n{d1['code'].strip()}\n```\nCandidate B:\n```{lang}\n{d2['code'].strip()}\n```\n{note}\n"
            f"Probe code:\n```ts\n{probe['body']}\n```\nObserved output:\n```\n{_both(r1, r2)}\n```\n"
            "Wherever they differ or fail, decide from the task requirements which behaviour is correct. If one candidate "
            "already meets every requirement, reply with exactly USE A or USE B and no code. Otherwise reply with the full "
            f"final module in one ```{lang} code block, built from the best parts of both.")
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    out, meta = ask(model, msgs, "synth", DIFF_BUDGET, sampling, max_tokens=REWRITE_TOKENS)
    new = _full_module(out["text"], min(d1["code"], d2["code"], key=len))
    outs, calls = [out], [meta]
    pick = re.findall(r"\bUSE\s+([AB])\b", out["text"])
    code, verdict = fallback(d1, d2)["code"], "fallback"
    if new and out["finish_reason"] != "length":
        errors = compile_alone(t, new)
        if errors:
            new, out2, meta2 = compile_fix(t, model, msgs, out["text"], errors)
            outs.append(out2)
            calls.append(meta2)
        if new:
            code, verdict = new, "synth"
            flat = re.sub(r"\s+", "", new)
            for name, d in (("picked A", d1), ("picked B", d2)):
                if flat == re.sub(r"\s+", "", d["code"]):
                    verdict = name
    elif pick:
        d = {"A": d1, "B": d2}[pick[-1]]
        if not d["errors"] or (d1["errors"] and d2["errors"]):
            code, verdict = d["code"], f"picked {pick[-1]}"
    return dict(code=code, verdict=verdict, outs=outs, calls=calls, wall=round(time.time() - t0, 2))


def probe_both(t, model: str, d1: dict, d2: dict, probe: dict, r1: dict, r2: dict, sampling: str) -> dict:
    """The diff decision once both drafts and the probe outputs exist."""
    if is_type_only(t):
        return dict(code=fallback(d1, d2)["code"], verdict="type-only", agreed=None, synth=None)
    same = not d1["errors"] and not d2["errors"] and agree(r1, r2)
    if same:
        return dict(code=d2["code"], verdict="agree", agreed=True, synth=None)
    s = synthesize(t, model, d1, d2, probe, r1, r2, sampling)
    return dict(code=s["code"], verdict=s["verdict"], agreed=False, synth=s)


# ---------------------------------------------------------------- entry point for src/eval.py

def _slim(res: dict) -> dict:
    return None if res is None else dict(load_error=res["load_error"], wall=res["wall"], clean=clean_run(res), text=render(res))


def solve(t, a):
    """a.arch in think | inspect | diff. Returns (final code, info) with the calls and stage records."""
    t0 = time.time()
    model, samp = a.model, a.think_sampling
    outs, calls, info = [], [], dict(arch=a.arch)

    def add(*things):
        for x in things:
            if x is None:
                continue
            outs.extend(x.get("outs") or [x["out"]])
            calls.extend(x.get("calls") or [x["meta"]])

    if a.arch == "think":
        d = draft(t, model, a.budget, samp)
        add(d)
        code = d["code"]
        info.update(repaired=d["repaired"], compiles=not d["errors"])
    else:
        d1 = draft(t, model, DIFF_BUDGET, samp) if a.arch == "think-inspect" else draft(t, model)
        add(d1)
        info["repaired"] = d1["repaired"]
        d2 = None
        if a.arch == "diff":
            d2 = draft(t, model, DIFF_BUDGET, samp)
            add(d2)
        stages = {"base": d1["code"]} | ({"draft2": d2["code"]} if d2 else {})
        probe = r1 = r2 = None
        if not is_type_only(t):
            probe = make_probe(t, model)
            add(probe)
            probe, res, fix = probed(t, model, probe, [d1] + ([d2] if d2 else []))
            add(fix)
            r1, r2 = res[0], res[1] if d2 else None
            info["probe_fixed"] = bool(fix)
        if a.arch in ("inspect", "think-inspect"):
            if probe is None:
                code, verdict = d1["code"], "type-only"
            else:
                i = inspect(t, model, d1, probe, r1, samp)
                add(i)
                code, verdict = i["code"], i["verdict"]
                info["reply"] = i["reply"][:6000]
        else:
            c = probe_both(t, model, d1, d2, probe, r1, r2, samp)
            add(c["synth"])
            code, verdict = c["code"], c["verdict"]
            info["agreed"] = c["agreed"]
        info.update(verdict=verdict, stage_codes=stages, probe=probe and probe["body"], probe_a=_slim(r1), probe_b=_slim(r2),
                    t_probe=round((r1 or {}).get("wall", 0) + (r2 or {}).get("wall", 0), 2))
    wall = round(time.time() - t0, 2)
    llm_s = round(sum(c["secs"] for c in calls), 2)
    info.update(seconds=wall, t_llm=llm_s, t_other=round(wall - llm_s, 2), code=code,
                think_tokens=sum(c["think_tokens"] for c in calls),
                out_tokens=sum(c["out_tokens"] or 0 for c in calls))
    info["tokens_per_sec"] = round(info["out_tokens"] / llm_s, 1) if llm_s else None
    info.update(runmetrics.task(outs, calls))
    return code, info


def grade_stages(t, info: dict, final_ok: bool, final_code: str):
    """Reporting only, after the answer is fixed: would the earlier drafts have passed? (paired rescues / regressions, oracle)"""
    for name, code in (info.get("stage_codes") or {}).items():
        info[f"{name}_passed"] = final_ok if code == final_code else run_tests_cat(t, code)[0]
    if "base_passed" in info:                      # passed on the very first answer (no compile retry, no later turn)
        info["first_pass"] = bool(info["base_passed"] and not info.get("repaired"))


def summarize(results: list) -> dict:
    n = len(results)
    mean = lambda k: round(sum(r.get(k) or 0 for r in results) / n, 2)  # noqa: E731
    thinks = [c["think_tokens"] for r in results for c in r.get("calls", []) if c.get("think_tokens")]
    code = [(c["out_tokens"] or 0) - c["think_tokens"] for r in results for c in r.get("calls", []) if c.get("kind") in ("draft", "retry")]
    out = dict(llm_s=mean("t_llm"), wall_s=mean("seconds"), probe_s=mean("t_probe"),
               think_tokens_mean=round(sum(thinks) / len(thinks)) if thinks else 0,
               draft_code_tokens_mean=round(sum(code) / len(code)) if code else 0)
    if any("verdict" in r for r in results):
        v = {}
        for r in results:
            v[r.get("verdict")] = v.get(r.get("verdict"), 0) + 1
        out["verdicts"] = v
    if any("base_passed" in r for r in results):
        out["base_pass"] = sum(bool(r.get("base_passed")) for r in results)
        out["rescued"] = sum(r["passed"] and not r.get("base_passed") for r in results)
        out["broken"] = sum(bool(r.get("base_passed")) and not r["passed"] for r in results)
    if any("draft2_passed" in r for r in results):
        out["draft2_pass"] = sum(bool(r.get("draft2_passed")) for r in results)
        out["oracle2"] = sum(bool(r.get("base_passed") or r.get("draft2_passed")) for r in results)
        out["agreed"] = sum(r.get("agreed") is True for r in results)
    return out
