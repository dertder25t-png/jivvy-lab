"""FIM orchestrator offline validation (FIM_ORCHESTRATOR.md section 8). DIAGNOSTIC ONLY.

  python tools/fim_diag.py score      # 8.1: teacher-forced per-token top-5 entropy of the frozen candidates (mixed tasks)
  python tools/fim_diag.py analyze    # 8.1: block score S vs hidden pass/fail -> AUC (+ cluster bootstrap CI)

Hygiene: the model only ever sees the task prompt + the candidate's own text. Hidden results (data/frozen meta) grade
the analysis after the fact and never reach a prompt. Nothing here is a score; nothing goes on the stat sheet.
Needs the 7B server (setup/gen_server.sh, CTX=32768 EXTRA="-np 4"). Outputs in logs/fim/ (git-ignored).
"""
import argparse
import concurrent.futures as cf
import json
import math
import random
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import guard  # noqa: E402

guard.ensure_capped()
from src import eval as ev  # noqa: E402

BASE = "http://127.0.0.1:8080"
FROZEN = ROOT / "data/frozen"
OUT = ROOT / "logs/fim"
W = 24            # tokens at the start of a body that make up the block score S
THETA = 1.0       # design trigger threshold (nats)
CATCH_LINE = ("- In `catch (error)` the `error` is `unknown`: use `if (error instanceof Error)` "
              "before reading `.name` or `.message`.\n")  # added after the freeze; the frozen candidates never saw it


def post(path, body, timeout=300):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


# ------------------------------------------------------------------ tasks / frozen candidates
def frozen_meta(tid):
    return json.loads((FROZEN / tid / "meta.json").read_text())


def cand_fail_kind(err: str):
    """'' pass; 'type' = tsc error; 'test' = hidden test failure; 'other'."""
    if not err:
        return ""
    if err.startswith("type error"):
        return "type"
    if err.startswith("test failed"):
        return "test"
    return "other"


def cand_rows(tid):
    m = frozen_meta(tid)
    errs = m["cand_hidden_err"]
    return [dict(i=i, ok=bool(m["cand_hidden"][i]), kind="" if m["cand_hidden"][i] else cand_fail_kind(errs[i] if i < len(errs) else "x"),
                 err=(errs[i] if i < len(errs) else "")) for i in range(len(m["cand_hidden"]))]


def mixed_tasks():
    out = []
    for d in sorted(FROZEN.iterdir()):
        h = json.loads((d / "meta.json").read_text())["cand_hidden"]
        if any(h) and not all(h):
            out.append(d.name)
    return out


def code_of(t, i):
    """(text to teacher-force, code_start char offset in it). The frozen candidates are plain (non-fast) generations:
    the reply is scored from its opening fence through the closing fence; blocks are searched in the code between them."""
    raw = (FROZEN / t["id"] / f"cand{i}.raw.txt").read_text()
    m = re.match(r"\s*```[^\n]*\n", raw)
    if not m:
        return None, 0
    end = raw.find("\n```", m.end())
    end = len(raw) if end < 0 else end + 4
    return raw[:end], m.end()


def chat_prefix(t):
    user = ev.build_prompt(t).replace(CATCH_LINE, "")  # frozen prompt = SYSTEM + build_prompt, as it stood at the freeze
    return f"<|im_start|>system\n{ev.SYSTEM}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n<|im_start|>assistant\n"


# ------------------------------------------------------------------ block extraction (brace scan on source text)
KW = {"if", "for", "while", "switch", "catch", "with", "return", "function", "constructor_"}
CTRL_RE = re.compile(r"(?:^|[\s;}])(?:if|for|while|switch|catch|with)\s*\(.*\)\s*$|(?:^|[\s;}])(?:else|try|finally|do)\s*$", re.S)
DECL_RE = re.compile(r"^(?:export\s+)?(?:default\s+)?(?:abstract\s+)?(?:declare\s+)?(?:class|interface|enum|namespace|module)\b")
METH_RE = re.compile(r"^(?:(?:public|private|protected|static|async|get|set|readonly|override)\s+)*\*?\s*([A-Za-z_$][\w$]*)\s*(?:<.*?>)?\s*\(.*\)\s*(?::.*)?$", re.S)
ASSIGN_RE = re.compile(r"^(?:export\s+)?(?:const|let|var)\s+([\w$]+)")
CALLEE_RE = re.compile(r"([\w$.]+)\s*\(\s*(?:async\s*)?\(?[^()]*\)?\s*(?::[^=]*)?=>\s*$", re.S)


def scan_blocks(src: str):
    """[(open_idx, close_idx, header)] for every {...} outside strings/comments. Header = text of the statement up to the brace."""
    n, i, pd, stmt = len(src), 0, 0, 0
    stack, blocks = [], []
    while i < n:
        c = src[i]
        nx = src[i + 1] if i + 1 < n else ""
        if c == "/" and nx == "/":
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and nx == "*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "\"'":
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            i = j + 1
            continue
        if c == "`":
            j, depth = i + 1, 0
            while j < n:
                if src[j] == "\\":
                    j += 2
                    continue
                if depth == 0 and src[j] == "`":
                    break
                if src[j] == "$" and src[j + 1:j + 2] == "{":
                    depth += 1
                    j += 2
                    continue
                if depth and src[j] == "}":
                    depth -= 1
                elif depth and src[j] == "{":
                    depth += 1
                j += 1
            i = j + 1
            continue
        if c == "(":
            pd += 1
        elif c == ")":
            pd = max(0, pd - 1)
        elif c == ";" and pd == 0:
            stmt = i + 1
        elif c == "{":
            stack.append((i, src[stmt:i], stmt, pd))
            stmt = i + 1
        elif c == "}" and stack:
            o, hdr, outer, opd = stack.pop()
            blocks.append((o, i, hdr))
            tail = src[i + 1:i + 40].lstrip()[:1]
            stmt = outer if (opd > 0 or tail in (">", ")", ",", "=", "|", "&", ".", "[", ":", "?")) else i + 1
        i += 1
    return blocks


def classify(header: str):
    """(kind, name) with kind in fn | arrow | ctrl | other."""
    h = " ".join(re.sub(r"//[^\n]*|/\*.*?\*/", " ", header, flags=re.S).split())
    if not h:
        return "other", ""
    if CTRL_RE.search(h):
        return "ctrl", ""
    if DECL_RE.match(h):
        return "other", ""
    if h.endswith("=>"):
        m = ASSIGN_RE.match(h)
        if m:
            return "arrow", m.group(1)
        m = CALLEE_RE.search(h)
        return "arrow", (m.group(1).split(".")[-1] if m else "anon")
    if re.search(r"\bfunction\b", h) and h.rstrip().endswith(")") or re.search(r"\bfunction\b.*\)\s*:", h):
        m = re.search(r"function\s*\*?\s*([\w$]+)", h)
        return "fn", (m.group(1) if m else "anon")
    m = METH_RE.match(h)
    if m and m.group(1) not in KW:
        return "fn", m.group(1)
    return "other", ""


def extract_blocks(code: str, min_lines=4):
    """Function/arrow/method bodies (and control blocks, kind 'ctrl') with a stable key for cross-candidate alignment."""
    out, seen = [], {}
    for o, c, hdr in sorted(scan_blocks(code)):
        kind, name = classify(hdr)
        if kind == "other":
            continue
        body = code[o + 1:c]
        if body.strip().count("\n") + 1 < min_lines:
            continue
        key = f"{kind}:{name}" if kind != "ctrl" else f"ctrl:{' '.join(hdr.split())[:40]}"
        k = seen.get(key, 0)
        seen[key] = k + 1
        out.append(dict(kind=kind, name=name, key=f"{key}#{k}", open=o, close=c, norm=re.sub(r"\s+", "", body),
                        lines=body.strip().count("\n") + 1))
    return out


# ------------------------------------------------------------------ step 8.1a: teacher-forced scoring
def tokenize(content, special):
    d = post("/tokenize", {"content": content, "add_special": False, "parse_special": special, "with_pieces": True})
    ids, blen = [], []
    for e in d["tokens"]:
        ids.append(e["id"])
        p = e["piece"]
        blen.append(len(p) if isinstance(p, list) else len(p.encode()))
    return ids, blen


def score_candidate(t, i, slot):
    f = OUT / "ent" / f"{t['id']}__{i}.json"
    if f.exists():
        return json.loads(f.read_text())
    code, cstart = code_of(t, i)
    if code is None:
        return None
    pre_ids, _ = tokenize(chat_prefix(t), True)
    ids, blen = tokenize(code, False)
    assert sum(blen) == len(code.encode()), (t["id"], i, sum(blen), len(code.encode()))
    top_ids, top_lps = [], []
    for k in range(len(ids)):
        d = post("/completion", {"prompt": pre_ids + ids[:k], "n_predict": 1, "temperature": 0, "n_probs": 5,
                                 "cache_prompt": True, "id_slot": slot})
        tl = d["completion_probabilities"][0]["top_logprobs"]
        top_ids.append([e["id"] for e in tl])
        top_lps.append([e["logprob"] for e in tl])
    res = dict(id=t["id"], cand=i, n_tokens=len(ids), ids=ids, blen=blen, top_ids=top_ids, top_lps=top_lps, text=code, code_start=cstart)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(res))
    return res


def cmd_score(a):
    tasks = {t["id"]: t for t in ev.load_tasks()}
    ids = a.tasks.split(",") if a.tasks else mixed_tasks()
    jobs = [(tasks[i], c) for i in ids for c in range(4)]
    print(f"scoring {len(jobs)} candidates of {len(ids)} tasks on 4 slots", flush=True)
    t0, done = time.time(), 0
    slots = list(range(4))
    with cf.ThreadPoolExecutor(4) as ex:
        futs = {}
        for n, (t, c) in enumerate(jobs):
            futs[ex.submit(score_candidate, t, c, slots[n % 4])] = (t["id"], c)
        for f in cf.as_completed(futs):
            done += 1
            r = f.result()
            print(f"[{done}/{len(jobs)}] {futs[f][0][:28]} c{futs[f][1]} tokens={r['n_tokens'] if r else None} {time.time() - t0:.0f}s", flush=True)


# ------------------------------------------------------------------ step 8.1b: block scores + AUC
def entropy_top5(lps):
    p = [math.exp(x) for x in lps]
    z = sum(p)
    p = [x / z for x in p]
    return -sum(x * math.log(x) for x in p if x > 0), p[0]


def block_scores(res):
    """Per block: S (mean H over the first W body tokens), plus alternatives for sensitivity checks."""
    starts, b = [], 0
    for L in res["blen"]:
        starts.append(b)
        b += L
    H = [entropy_top5(l) for l in res["top_lps"]]
    text, c0 = res["text"], res["code_start"]
    code = text[c0:]
    base = len(text[:c0].encode())
    out = []
    for blk in extract_blocks(code):
        bs = base + len(code[:blk["open"] + 1].encode())
        be = base + len(code[:blk["close"]].encode())
        idx = [k for k, s in enumerate(starts) if bs <= s < be]
        if len(idx) < 4:
            continue
        hs = [H[k][0] for k in idx]
        m = [H[k][1] for k in idx]
        w = idx[:W]
        out.append(dict(blk, S=sum(H[k][0] for k in w) / len(w), low=any(H[k][1] < 0.35 for k in w),
                        S_all=sum(hs) / len(hs), H_max=max(hs), min_top1=min(m), ntok=len(idx)))
    return out


def auc(pairs):
    """pairs: [(score_fail, score_pass)] -> P(fail > pass), ties 1/2."""
    if not pairs:
        return float("nan")
    return sum(1.0 if f > p else 0.5 if f == p else 0.0 for f, p in pairs) / len(pairs)


def cmd_analyze(a):
    tasks = {t["id"]: t for t in ev.load_tasks()}
    data = {}
    for tid in mixed_tasks():
        rows = cand_rows(tid)
        for r in rows:
            f = OUT / "ent" / f"{tid}__{r['i']}.json"
            r["blocks"] = block_scores(json.loads(f.read_text())) if f.exists() else None
        data[tid] = rows
    # per-task lists of comparisons
    SIGS = ["S", "S_all", "H_max"]
    comp = {s: {} for s in SIGS}                 # differing aligned fn/arrow blocks: tid -> [(s_fail, s_pass, kind)]
    cand_level = {}                              # tid -> [(maxS_fail, maxS_pass, kind)]
    nblocks_diff = 0
    for tid, rows in data.items():
        for P in [r for r in rows if r["ok"] and r["blocks"] is not None]:
            for F in [r for r in rows if not r["ok"] and r["blocks"] is not None]:
                bp = {b["key"]: b for b in P["blocks"] if b["kind"] != "ctrl"}
                bf = {b["key"]: b for b in F["blocks"] if b["kind"] != "ctrl"}
                for k in bp.keys() & bf.keys():
                    if bp[k]["norm"] != bf[k]["norm"]:
                        nblocks_diff += 1
                        for s in SIGS:
                            comp[s].setdefault(tid, []).append((bf[k][s], bp[k][s], F["kind"]))
                fp = [b["S"] for b in P["blocks"] if b["kind"] != "ctrl"]
                ff = [b["S"] for b in F["blocks"] if b["kind"] != "ctrl"]
                if fp and ff:
                    cand_level.setdefault(tid, []).append((max(ff), max(fp), F["kind"]))

    def pooled(d, kinds=None):
        return [(f, p) for v in d.values() for f, p, k in v if kinds is None or k in kinds]

    def macro(d, kinds=None):
        per = [auc([(f, p) for f, p, k in v if kinds is None or k in kinds]) for v in d.values()]
        per = [x for x in per if not math.isnan(x)]
        return sum(per) / len(per) if per else float("nan"), len(per)

    def boot(d, kinds=None, n=2000, seed=1):
        rnd = random.Random(seed)
        tids = [t for t, v in d.items() if any(kinds is None or k in kinds for _, _, k in v)]
        vals = []
        for _ in range(n):
            ps = []
            for t in (rnd.choice(tids) for _ in tids):
                ps += [(f, p) for f, p, k in d[t] if kinds is None or k in kinds]
            vals.append(auc(ps))
        vals.sort()
        return vals[int(0.025 * n)], vals[int(0.975 * n)]

    rep = {"tasks_with_mixed_cands": len(data), "differing_block_pairs": nblocks_diff}
    for name, d in [("block S (differing aligned blocks)", comp["S"]), ("block S_all", comp["S_all"]), ("block H_max", comp["H_max"]),
                    ("candidate max-S", cand_level)]:
        for kn, kinds in [("all failures", None), ("logic/test failures", {"test"}), ("type-error failures", {"type"})]:
            ps = pooled(d, kinds)
            if not ps:
                continue
            lo, hi = boot(d, kinds)
            m, nt = macro(d, kinds)
            rep[f"{name} | {kn}"] = dict(n_pairs=len(ps), tasks=nt, auc_pooled=round(auc(ps), 3), auc_task_macro=round(m, 3), ci95=[round(lo, 3), round(hi, 3)])
    # trigger view: how often would theta fire and where
    fire = {"fail": [0, 0], "pass": [0, 0]}
    for rows in data.values():
        for r in rows:
            for b in (r["blocks"] or []):
                if b["kind"] == "ctrl":
                    continue
                g = fire["pass" if r["ok"] else "fail"]
                g[0] += b["S"] > THETA
                g[1] += 1
    rep["fires_S>theta (blocks fired, blocks total)"] = fire
    (OUT / "analysis.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("score")
    s.add_argument("--tasks", default="")
    sp.add_parser("analyze")
    a = ap.parse_args()
    {"score": cmd_score, "analyze": cmd_analyze}[a.cmd](a)
