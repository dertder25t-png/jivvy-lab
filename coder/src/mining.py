"""Non-eval task pool and repair-pair mining for diff-distilled compiler repair (docs/research/DIFF_REPAIR_PLAN.md).

Three pieces:
  - EvalGuard: refuses any task that is too close to a frozen eval task (12-word shingles on all text, or
    title / prompt word overlap). Reads only data/eval/tasks.jsonl (prompts and criteria), never tests or references.
  - expansion: asks the local model for NEW task specs in the eval's format, a few seeds at a time.
  - mine_one: the exact plain + one-tsc-retry pipeline of src/eval.py on a non-eval task; returns a pair record.
"""
import json
import random
import re
import time

from .config import path

SHINGLE = 12
TITLE_JACCARD_MAX = 0.6     # share of title words in common (stop words removed)
PROMPT_JACCARD_MAX = 0.5    # share of prompt identifier/content words in common
_STOP = set("a an and the of to in on for with by from or as is are be that this it its into at "
            "export function returns return returning type types class component hook using use".split())
TOPICS = ("typescript", "react", "node")
DIFFS = ("easy", "hard")


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def content(text: str) -> set[str]:
    return {w for w in words(text) if w not in _STOP and len(w) > 2}


def stems(text: str) -> set[str]:
    """Crude 5-letter stems of a title's content words ("chunking" and "chunked" both give "chunk")."""
    return {w[:5] for w in content(text) if not w.isdigit()}


TITLE_STEMS_MAX = 1         # two shared title stems ("token bucket", "deep freeze") = same concept


def shingles(text: str) -> set:
    w = words(text)
    return {tuple(w[i:i + SHINGLE]) for i in range(max(0, len(w) - SHINGLE + 1))}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def task_text(t: dict) -> str:
    return " ".join([t.get("title", ""), t.get("prompt", ""), *t.get("criteria", [])])


class EvalGuard:
    """Index of the frozen eval tasks' public text (tasks.jsonl only). why(task) -> reason string, or '' if clean."""

    def __init__(self, eval_tasks: list | None = None):
        if eval_tasks is None:
            eval_tasks = [json.loads(l) for l in path("data/eval/tasks.jsonl").read_text().splitlines() if l.strip()]
        self.ids = {t["id"] for t in eval_tasks}
        self.sh = set().union(*(shingles(task_text(t)) for t in eval_tasks)) if eval_tasks else set()
        self.titles = [(t["id"], content(t.get("title", ""))) for t in eval_tasks]
        self.stems = [(t["id"], stems(t.get("title") or t["id"].split("-", 2)[-1].replace("-", " "))) for t in eval_tasks]
        self.prompts = [(t["id"], content(t.get("prompt", ""))) for t in eval_tasks]

    def why(self, t: dict) -> str:
        if t.get("id") in self.ids:
            return "id is an eval id"
        if shingles(task_text(t)) & self.sh:
            return f"shares a {SHINGLE}-word run with the eval"
        ct, cp = content(t.get("title", "")), content(t.get("prompt", ""))
        for eid, et in self.titles:
            if jaccard(ct, et) > TITLE_JACCARD_MAX:
                return f"title too close to {eid}"
        st_ = stems(t.get("title", ""))
        for eid, es in self.stems:
            if len(st_ & es) > TITLE_STEMS_MAX:
                return f"same concept as {eid} (title words {sorted(st_ & es)})"
        for eid, ep in self.prompts:
            if jaccard(cp, ep) > PROMPT_JACCARD_MAX:
                return f"prompt too close to {eid}"
        return ""


def valid(t: dict) -> str:
    """Schema check for a pool task ('' if fine)."""
    if t.get("topic") not in TOPICS:
        return "bad topic"
    if t.get("difficulty") not in DIFFS:
        return "bad difficulty"
    if not isinstance(t.get("prompt"), str) or len(t["prompt"]) < 40 or not re.search(r"\b[Ee]xport\b", t["prompt"]):
        return "prompt must say what to export"
    c = t.get("criteria")
    if not isinstance(c, list) or not 2 <= len(c) <= 6 or not all(isinstance(x, str) and len(x) > 10 for x in c):
        return "need 2-6 criteria"
    if not isinstance(t.get("title"), str) or not t["title"].strip():
        return "missing title"
    return ""


class Dedup:
    """Rejects pool tasks too close to tasks already accepted (same thresholds as EvalGuard)."""

    def __init__(self):
        self.sh, self.titles, self.prompts = set(), [], []

    def add_if_new(self, t: dict) -> bool:
        s, ct, cp = shingles(task_text(t)), content(t["title"]), content(t["prompt"])
        if s & self.sh or any(jaccard(ct, x) > TITLE_JACCARD_MAX for x in self.titles) \
                or any(jaccard(cp, x) > PROMPT_JACCARD_MAX for x in self.prompts):
            return False
        self.sh |= s
        self.titles.append(ct)
        self.prompts.append(cp)
        return True


# ---------------- expansion ----------------
EXPAND_SYSTEM = ("You write programming exercises for a TypeScript test suite. Reply with JSON only: an array of task "
                 "objects, no prose and no code fences.")


def expand_messages(seeds: list, topic: str, difficulty: str, n: int, avoid_titles: list) -> list:
    shown = [{k: s[k] for k in ("topic", "difficulty", "title", "prompt", "criteria")} for s in seeds]
    avoid = "; ".join(avoid_titles[-60:])
    user = (f"Here are example tasks:\n{json.dumps(shown, indent=1)}\n\n"
            f"Write {n} NEW tasks with topic \"{topic}\" and difficulty \"{difficulty}\", same JSON fields. Rules:\n"
            "- Each task asks for a small module with named exports and states the exact exported names and signatures.\n"
            "- 3 or 4 criteria, each one concrete and testable (edge cases, errors thrown, no mutation, cleanup).\n"
            "- Only React and Node built-ins; nothing that needs the network.\n"
            "- Pick different problems from the examples and from each other: vary the domain (parsing, data "
            "structures, async control, UI state, files, text, dates, math, caching, validation).\n"
            + (f"- Do not repeat any of these titles or ideas: {avoid}\n" if avoid else ""))
    return [{"role": "system", "content": EXPAND_SYSTEM}, {"role": "user", "content": user}]


def parse_tasks(text: str) -> list:
    """Best-effort: the first JSON array in the reply (fences allowed)."""
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [d for d in data if isinstance(d, dict)]


def sample_seeds(pool: list, topic: str, k: int, rng: random.Random) -> list:
    same = [t for t in pool if t["topic"] == topic]
    return rng.sample(same, min(k, len(same)))


# ---------------- mining ----------------
def repair_user_message(errors: str, lang: str) -> str:
    """Word for word the retry message of src/eval.py's repair_retry (keep in sync)."""
    return ("Checking your module (strict TypeScript) found:\n"
            f"```\n{errors}\n```\nFix these errors. Reply with the full corrected "
            f"module in one ```{lang} code block.")


def mine_one(t: dict, model: str, chat, compile_alone, build_prompt, extract_code, system: str) -> dict:
    """Plain draft at temp 0; if it fails tsc alone, one retry with the compiler output (as in src/eval.py).
    chat / compile_alone / build_prompt / extract_code are passed in so tests can stub them."""
    lang = "tsx" if t["topic"] == "react" else "ts"
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": build_prompt(t)}]
    t0 = time.time()
    out = chat(model, msgs, max_tokens=2048, temperature=0)
    draft = extract_code(out["text"])
    errors = compile_alone(t, draft, max_lines=15)
    rec = dict(id=t["id"], topic=t["topic"], difficulty=t["difficulty"], source="mined-non-eval",
               draft_code=draft, draft_errors=errors, draft_tsc_clean=not errors,
               draft_finish=out.get("finish_reason"), llm_s=out["seconds"])
    if errors:
        msgs2 = msgs + [{"role": "assistant", "content": out["text"]},
                        {"role": "user", "content": repair_user_message(errors, lang)}]
        out2 = chat(model, msgs2, max_tokens=2048, temperature=0)
        fix = extract_code(out2["text"])
        fix_errors = compile_alone(t, fix, max_lines=15)
        rec.update(fix_code=fix, fix_errors=fix_errors, fix_tsc_clean=not fix_errors,
                   fix_finish=out2.get("finish_reason"), llm_s=round(out["seconds"] + out2["seconds"], 2))
    rec["pair"] = bool(errors) and rec.get("fix_tsc_clean", False) and rec.get("fix_code", "").strip() != draft.strip()
    rec["trainable"] = rec["pair"]
    rec["wall_s"] = round(time.time() - t0, 2)
    return rec
