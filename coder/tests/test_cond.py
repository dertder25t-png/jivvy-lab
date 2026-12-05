from collections import Counter

import pytest

from src import cond, eval as ev, freeze


def _tasks():
    return [{"id": f"{topic}-{d}-{i:02d}", "topic": topic, "difficulty": d}
            for topic, n in (("typescript", 35), ("react", 35), ("node", 30))
            for i in range(n) for d in ["easy" if i < n * 0.6 else "hard"]]


def test_slice_is_deterministic_and_stratified():
    a, b = ev.stratified_slice(_tasks(), 25), ev.stratified_slice(_tasks(), 25)
    assert a == b and len({t["id"] for t in a}) == 25
    assert all(8 <= n <= 9 or n == 7 for n in Counter(t["topic"] for t in a).values())


def test_timing_split():
    assert ev.timing({"llm_s": 10, "t_tsc_repair": 1}, 11.5, 2) == {"llm_s": 10, "harness_s": 3, "wall_s": 13.5}


def test_repair_prompt_has_only_task_draft_and_diagnostics():
    t = {"id": "x", "topic": "node", "prompt": "Export `f`.", "criteria": ["returns 1"]}
    draft = "export const f = () => 1"
    msgs = cond.repair_messages(t, draft, "solution.ts(1,1): error TS1005")
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[1]["content"] == ev.build_prompt(t)
    assert msgs[2]["content"] == f"```ts\n{draft}\n```"
    assert "TS1005" in msgs[3]["content"]


def test_freeze_guard_blocks_hidden_tests():
    hidden = next(ev.path("data/eval/tasks").glob("*"))
    target = next(hidden.glob("solution.test.*"))
    with pytest.raises(freeze.FreezeViolation), freeze.sealed():
        open(target)
    open(target).close()  # inert outside the sealed block
