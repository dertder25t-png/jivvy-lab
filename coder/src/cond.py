"""--mode cond-think768: plain draft; only if tsc rejects it, ONE thinking repair (budget 768).

The repair sees the original task prompt, the model's own draft code and the compiler diagnostics on that
draft, nothing else (no tests).
Hidden tests are only used by src/eval.py grading, after solve() has returned.
"""
import time
from collections import Counter

from . import runmetrics
from .eval import SYSTEM, build_prompt, compile_alone, extract_code, run_tests_cat
from .moonshot import ask

BUDGET = 768


def repair_messages(t, draft: str, errors: str) -> list:
    """Task prompt, the model's own draft (so the error line numbers mean something), then the tsc output."""
    lang = "tsx" if t["topic"] == "react" else "ts"
    user = (f"Your module failed the strict TypeScript check with:\n"
            f"```\n{errors}\n```\nFix it so that it has none of these errors. "
            f"Reply with the full corrected module in one ```{lang} code block.")
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(t)},
            {"role": "assistant", "content": f"```{lang}\n{draft.rstrip()}\n```"},
            {"role": "user", "content": user}]


def solve(t, a):
    """Returns (final code, info)."""
    t0 = time.time()
    out, meta = ask(a.model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(t)}], "draft")
    outs, calls = [out], [meta]
    code = draft = extract_code(out["text"])
    t_c = time.time()
    errors = compile_alone(t, draft)
    tsc_s = time.time() - t_c
    repair_s = 0.0
    if errors:
        out2, meta2 = ask(a.model, repair_messages(t, draft, errors), "repair", BUDGET, a.think_sampling)
        outs.append(out2)
        calls.append(meta2)
        repair_s = meta2["secs"]
        if "```" in out2["text"]:  # no module in the reply: keep the draft
            code = extract_code(out2["text"])
    wall = time.time() - t0
    llm_s = meta["secs"] + repair_s
    info = dict(mode="cond-think768", seconds=round(wall, 2), t_llm=round(llm_s, 2), t_other=round(wall - llm_s, 2),
                llm_draft_s=meta["secs"], harness_tsc_s=round(tsc_s, 2), llm_repair_s=repair_s,
                think_triggered=bool(errors), repaired=bool(errors), code=code, draft_code=draft,
                think_tokens=sum(c.get("think_tokens") or 0 for c in calls),
                out_tokens=sum(c["out_tokens"] or 0 for c in calls))
    info["tokens_per_sec"] = round(info["out_tokens"] / llm_s, 1) if llm_s else None
    info.update(runmetrics.task(outs, calls))
    return code, info


def grade_draft(t, info: dict, final_ok: bool, final_code: str):
    """Reporting only, after the final answer is fixed: would the plain draft have passed?"""
    draft = info["draft_code"]
    info["base_passed"] = final_ok if draft == final_code else run_tests_cat(t, draft)[0]
    info["first_pass"] = info["base_passed"]


def summarize(results: list) -> dict:
    n = len(results)
    total = lambda k: sum(r.get(k) or 0 for r in results)  # noqa: E731
    return dict(first_answer_pass=sum(bool(r["base_passed"]) for r in results),
                post_repair_pass=sum(bool(r["passed"]) for r in results),
                think_triggered_count=sum(bool(r["think_triggered"]) for r in results),
                rescued=sum(r["passed"] and not r["base_passed"] for r in results),
                broken=sum(r["base_passed"] and not r["passed"] for r in results),
                llm_s=round(total("llm_s") / n, 2), harness_s=round(total("harness_s") / n, 2),
                llm_draft_s=round(total("llm_draft_s") / n, 2), llm_repair_s=round(total("llm_repair_s") / n, 2),
                harness_tsc_s=round(total("harness_tsc_s") / n, 2),
                peak_vram_mb=max((r.get("vram_mb") or 0 for r in results), default=None),
                fail_categories=dict(Counter(r["category"] for r in results if r.get("category"))))
