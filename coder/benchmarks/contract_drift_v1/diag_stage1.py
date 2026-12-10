"""Stage-1 SFT diagnostic (local, read-only, zero CU). Answers:
 1. Template parity: llama-server (--jinja, enable_thinking=false) prompt vs train_sft_coldstart.render() prompt,
    char + token level; and what the finish_reason=length completions look like.
 2. Full tsc error distribution on epoch-3 train k4 vs train baseline (re-runs tsc: stored detail is cut to 600 chars).
 3. Held-out regressions: t4, t9 and new vitest_fail samples.
Run with the repo venv (needs transformers):  ../../../.venv/bin/python diag_stage1.py [--workers 4]"""
import argparse, collections, json, re, shutil, statistics, sys, tempfile, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reward_verifier as rv  # noqa: E402

R = HERE / "results"
SERVER = "http://127.0.0.1:8080"
HF_MODEL = "google/gemma-4-12B-it"
PASS = {"pass", "pass_concise"}
TS_RE = re.compile(r"error (TS\d+)")


def load(name):
    return [json.loads(l) for l in (R / name).read_text().splitlines() if l.strip()]


def post(path, body):
    req = urllib.request.Request(SERVER + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def hr(t):
    print(f"\n{'=' * 100}\n{t}\n{'=' * 100}")


# ---------------------------------------------------------------- 1. template parity
MARKERS = ["<bos>", "<|turn>system", "<|think|>", "<|channel>thought\n<channel|>", "<|channel>", "<channel|>",
           "<turn|>", "<|turn>user", "<|turn>model\n"]


def template_audit():
    hr("1. TEMPLATE PARITY  (llama-server /apply-template + /tokenize  vs  train_sft_coldstart.render)")
    from transformers import AutoTokenizer
    sys.path.insert(0, str(HERE))
    from train_sft_coldstart import render
    tok = AutoTokenizer.from_pretrained(HF_MODEL, local_files_only=True)
    row = load("train_sft_v1.jsonl")[0]
    msgs = row["prompt"]
    sft_p, sft_c = render(tok, row)
    sft_ids = tok(sft_p, add_special_tokens=False)["input_ids"]  # render() text carries its own <bos>
    sft_ids_default = tok(sft_p)["input_ids"]                   # what the trainer's default tokenization gives

    variants = {}
    for label, kw in (("server enable_thinking=false (run_baseline)", {"enable_thinking": False}),
                      ("server no kwargs", None)):
        body = {"messages": msgs}
        if kw is not None:
            body["chat_template_kwargs"] = kw
        variants[label] = post("/apply-template", body)["prompt"]
    hf_think_false = tok.apply_chat_template(msgs, add_generation_prompt=True, tokenize=False, enable_thinking=False)
    srv = variants["server enable_thinking=false (run_baseline)"]
    srv_ids = post("/tokenize", {"content": srv, "add_special": True, "parse_special": True})["tokens"]
    bos = tok.bos_token_id

    try:
        props = json.loads(urllib.request.urlopen(SERVER + "/props", timeout=10).read())
        gguf_tmpl = props.get("chat_template", "")
        hf_tmpl = (Path(tok.name_or_path) / "chat_template.jinja") if Path(tok.name_or_path).is_dir() else None
        hf_tmpl_txt = tok.chat_template or ""
        print(f"GGUF-embedded template == HF tokenizer template: {gguf_tmpl.strip() == hf_tmpl_txt.strip()} "
              f"(gguf {len(gguf_tmpl)} chars, hf {len(hf_tmpl_txt)} chars)")
    except Exception as e:  # noqa: BLE001
        print(f"/props unavailable: {e}")

    print(f"\ntask row: {row['task']}")
    print(f"{'source':48} {'chars':>7} " + " ".join(f"{m!r:>12}"[:14] for m in MARKERS))
    for label, s in [("SFT render() prompt (train)", sft_p), *variants.items(),
                     ("HF apply_chat_template enable_thinking=False", hf_think_false)]:
        print(f"{label:48} {len(s):7} " + " ".join(f"{s.count(m):>14}" for m in MARKERS))

    print("\nPrompt HEAD / TAIL (repr):")
    for label, s in (("SFT", sft_p), ("SRV", srv)):
        print(f"  {label} head: {s[:70]!r}")
        print(f"  {label} tail: {s[-70:]!r}")
    print(f"  SFT completion tail: {sft_c[-40:]!r}")

    if sft_p == srv:
        print("\nCHAR DIFF: IDENTICAL (SFT prompt == server prompt)")
    else:
        i = next((k for k, (a, b) in enumerate(zip(sft_p, srv)) if a != b), min(len(sft_p), len(srv)))
        print(f"\nCHAR DIFF: first mismatch at char {i}  (len sft {len(sft_p)} vs srv {len(srv)})")
        print(f"  sft[{i - 30}:{i + 60}] = {sft_p[max(0, i - 30):i + 60]!r}")
        print(f"  srv[{i - 30}:{i + 60}] = {srv[max(0, i - 30):i + 60]!r}")
        if sft_p.startswith("<bos>") and sft_p[5:] == srv:
            print("  -> differ ONLY by leading <bos> (server adds BOS at tokenization)")

    def bos_info(ids):
        return f"len={len(ids)} BOS@0={ids[0] == bos} BOS_count={ids.count(bos)} head={ids[:6]} tail={ids[-8:]}"
    print("\nTOKENS:")
    print(f"  SFT (train, add_special_tokens=False): {bos_info(sft_ids)}")
    print(f"  SFT (tok() default)                  : {bos_info(sft_ids_default)}")
    print(f"  SERVER (/tokenize add_special=True)  : {bos_info(srv_ids)}")
    if sft_ids == srv_ids:
        print("  TOKEN DIFF: IDENTICAL token ids")
    else:
        j = next((k for k, (a, b) in enumerate(zip(sft_ids, srv_ids)) if a != b), min(len(sft_ids), len(srv_ids)))
        print(f"  TOKEN DIFF: first mismatch at idx {j}: sft {sft_ids[j:j + 6]} vs srv {srv_ids[j:j + 6]}")
        print(f"    sft decode: {tok.decode(sft_ids[j:j + 6])!r} | srv decode: {tok.decode(srv_ids[j:j + 6])!r}")

    # --- length-capped completions
    print("\nCUT-OFF (finish_reason=length) completions in stage1_epoch3_train_k4.jsonl:")
    print(f"  {'task':28} {'s':>1} {'tok':>5} {'tier':16} {'thought?':8} {'uniqLines':>9} {'topLine x':>9}  tail")
    for r in load("stage1_epoch3_train_k4.jsonl"):
        if r["finish_reason"] != "length":
            continue
        t = r["raw_completion"]
        thought = any(m in t for m in ("<|channel>", "<channel|>", "<|think|>", "thought\n"))
        lines = [l.strip() for l in t.splitlines() if l.strip()]
        top = collections.Counter(lines).most_common(1)[0] if lines else ("", 0)
        uniq = len(set(lines)) / max(1, len(lines))
        print(f"  {r['task'][:28]:28} {r['sample']:>1} {r['completion_tokens']:>5} {r['tier'][:16]:16} {str(thought):8} "
              f"{uniq:9.2f} {top[1]:>9}  {t[-70:]!r}")
        if top[1] >= 5:
            print(f"  {'':28}   most repeated line: {top[0][:90]!r}")


# ---------------------------------------------------------------- 2/3. tsc re-run
def tsc_errors(task_dir: Path, files: dict) -> tuple[list[str], str]:
    task = json.loads((task_dir / "task.json").read_text())
    tmp = Path(tempfile.mkdtemp(prefix="cdv1diag_"))
    try:
        rv._build_workspace(task_dir, task, files, tmp)
        env = {k: v for k, v in __import__("os").environ.items() if k != "NODE_OPTIONS"}
        rc, out, to = rv._run(["node_modules/.bin/tsc", "--noEmit", "-p", "tsconfig.json"], tmp, 60, env)
        if to:
            return ["TIMEOUT"], out
        return TS_RE.findall(out or ""), out or ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def vitest_fails(task_dir: Path, files: dict) -> list[str]:
    """Re-run vitest on a sample; return failing test names + first assertion line (stored detail is only the tail)."""
    import os
    task = json.loads((task_dir / "task.json").read_text())
    tmp = Path(tempfile.mkdtemp(prefix="cdv1diag_"))
    try:
        rv._build_workspace(task_dir, task, files, tmp)
        env = {k: v for k, v in os.environ.items() if k != "NODE_OPTIONS"}; env["CI"] = "1"
        _, out, _ = rv._run(["node_modules/.bin/vitest", "run"], tmp, 90, env)
        out = re.sub(r"\x1b\[[0-9;]*m", "", out or "")
        names = sorted({m.strip()[:90] for m in re.findall(r"(?:FAIL|×)\s+[^\n]*?>\s*([^\n]+)", out)})
        why = re.findall(r"((?:AssertionError|Error|TestingLibraryElementError)[^\n]{0,120})", out)
        return names + ([f"why: {why[0]}"] if why else [])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bucket(n):
    return "0" if n == 0 else "1" if n == 1 else "2-3" if n <= 3 else "4-6" if n <= 6 else "7+"


def run_tsc(rows, tasks_dir, workers):
    def one(r):
        if not r.get("files"):
            return r, None, ""
        return (r, *tsc_errors(HERE / tasks_dir / r["task"], r["files"]))
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, rows))


def tsc_section(workers):
    hr("2. TSC ERROR DISTRIBUTION  (full tsc re-run on stored files)  epoch_3 train k4  vs  train baseline (v2)")
    res = {}
    for label, fn in (("epoch3", "stage1_epoch3_train_k4.jsonl"), ("baseline", "train_screen_k4_v2.jsonl")):
        res[label] = run_tsc(load(fn), "train_tasks", workers)
    for label, out in res.items():
        fails = [(r, e) for r, e, _ in out if r["tier"] == "tsc_fail"]
        codes = collections.Counter(c for _, e in fails for c in (e or []))
        hist = collections.Counter(bucket(len(e or [])) for _, e in fails)
        print(f"\n[{label}] tsc_fail samples: {len(fails)}   total errors: {sum(codes.values())}   "
              f"median errs/sample: {statistics.median([len(e or []) for _, e in fails]) if fails else 0}")
        print("  top-10 codes: " + ", ".join(f"{c}={n}" for c, n in codes.most_common(10)))
        print("  errs/sample : " + "  ".join(f"{b}:{hist.get(b, 0)}" for b in ("0", "1", "2-3", "4-6", "7+"))
              + ("   (0 = tsc_fail per stored row but clean on re-run -> flaky/timeout)" if hist.get("0") else ""))

    # 0/4 tasks (epoch 3) and their per-sample error counts
    by_task = collections.defaultdict(list)
    for r, e, _ in res["epoch3"]:
        by_task[r["task"]].append((r, e))
    zero = {t: v for t, v in by_task.items() if not any(r["tier"] in PASS for r, _ in v)}
    print(f"\n0/4 tasks on epoch_3 train: {len(zero)}   (shaping-active = variance in tsc error count across 4 samples)")
    print(f"  {'task':30} {'tiers':42} {'tsc errs per sample':22} {'min':>3} {'var(all)':>8} {'var(no hatch)':>13}")
    active_all = active_nohatch = near = 0
    for t, v in sorted(zero.items()):
        v = sorted(v, key=lambda x: x[0]["sample"])
        cnts = [len(e) if e is not None else -1 for _, e in v]
        nh = [c for (r, _), c in zip(v, cnts) if r["tier"] != "any_escape_hatch" and c >= 0]
        va, vn = len(set(c for c in cnts if c >= 0)) > 1, len(set(nh)) > 1
        active_all += va; active_nohatch += vn
        mn = min([c for c in cnts if c >= 0], default=-1)
        near += 0 <= mn <= 2
        tiers = ",".join({"tsc_fail": "tsc", "vitest_fail": "vit", "any_escape_hatch": "hatch"}.get(r["tier"], r["tier"])
                         for r, _ in v)
        print(f"  {t[:30]:30} {tiers[:42]:42} {str(cnts):22} {mn:>3} {str(va):>8} {str(vn):>13}")
    print(f"  -> shaping-active (any variance): {active_all}/{len(zero)}   excluding escape-hatch samples: "
          f"{active_nohatch}/{len(zero)}   tasks with a sample <=2 tsc errors (0 = compiles, fails vitest): {near}/{len(zero)}")
    print("     (count -1 = no files parsed)")
    return res


def heldout_section(workers):
    hr("3. HELD-OUT REGRESSIONS  t4 / t9 / vitest_fail   (baseline_v2(+hard) -> epoch1 -> epoch2 -> epoch3, k=8)")
    srcs = [("base", load("baseline_v2.jsonl") + load("baseline_v2_hard.jsonl")),
            ("e1", load("stage1_epoch1_eval.jsonl")), ("e2", load("stage1_epoch2_eval.jsonl")),
            ("e3", load("stage1_epoch3_eval.jsonl"))]
    short = {"tsc_fail": "tsc", "vitest_fail": "vit", "any_escape_hatch": "hatch", "pass_concise": "P", "pass": "P"}
    for pre in ("t4_", "t9_"):
        print(f"\n--- {pre[:-1]} ---")
        for label, rows in srcs:
            rs = [r for r in rows if r["task"].startswith(pre)]
            if not rs:
                continue
            c = collections.Counter(short.get(r["tier"], r["tier"]) for r in rs)
            fails = [r for r in rs if r["tier"] not in PASS]
            out = run_tsc([r for r in fails if r["tier"] == "tsc_fail"], "tasks", workers)
            codes = collections.Counter(x for _, e, _ in out for x in (e or []))
            toks = statistics.median(r["completion_tokens"] for r in rs)
            ln = sum(r["finish_reason"] == "length" for r in rs)
            print(f"  {label:4} {rs[0]['task'][:24]:24} pass {c.get('P', 0)}/{len(rs)}  {dict(c)}  "
                  f"medTok {toks:.0f} len-cut {ln}  tsc codes: {dict(codes.most_common(5))}")
            if label in ("e2", "e3") and out:
                first = out[0][2]
                msgs = sorted({m.strip()[:150] for m in re.findall(r"error TS\d+: [^\n]+", first)})[:3]
                for m in msgs:
                    print(f"       e.g. {m}")
            for r in fails:
                if r["tier"] == "any_escape_hatch" and label in ("e2", "e3"):
                    print(f"       hatch s{r['sample']}: {r['detail'][:120]}")
    print("\n--- held-out vitest_fail samples (baseline_v2+hard had 0) ---")
    for label, rows in srcs[1:]:
        for r in rows:
            if r["tier"] == "vitest_fail":
                d = r["detail"]
                fx = vitest_fails(HERE / "tasks" / r["task"], r["files"])
                print(f"  {label} {r['task'][:24]:24} s{r['sample']} tok {r['completion_tokens']:>5}: " + " | ".join(fx)[:260])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--skip", default="", help="comma list of sections to skip: 1,2,3")
    a = ap.parse_args()
    skip = set(a.skip.split(","))
    if "1" not in skip:
        try:
            template_audit()
        except Exception as e:  # noqa: BLE001
            print(f"TEMPLATE AUDIT FAILED: {type(e).__name__}: {e}")
    if "2" not in skip:
        tsc_section(a.workers)
    if "3" not in skip:
        heldout_section(a.workers)


if __name__ == "__main__":
    main()
