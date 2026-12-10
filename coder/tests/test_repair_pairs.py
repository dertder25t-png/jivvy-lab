import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import repair_pairs as rp  # noqa: E402
from src.diffmask import IGNORE, changed_fraction, changed_mask, diff_labels  # noqa: E402

DRAFT = "export function f(x: number) {\n  return x.toFixed(2)\n}\n"
FIX = "export function f(x: number): string {\n  return x.toFixed(2)\n}\n"


def _row(i, passed, repaired, category=None, first_pass=False):
    r = dict(id=f"ts-{i:02d}", topic="typescript", difficulty="easy", passed=passed, category=category,
             first_pass=first_pass, code=FIX if repaired else DRAFT)
    if repaired:
        r["repaired"] = True
        r["calls"] = [{"text": f"```ts\n{DRAFT}```"}, {"text": f"```ts\n{FIX}```"}]
    return r


def test_mask_marks_only_inserted_tokens():
    assert changed_mask([1, 2, 3, 4], [1, 2, 9, 3, 4]) == [False, False, True, False, False]
    assert changed_mask([1, 2, 3, 4], [1, 7, 3, 4]) == [False, True, False, False]
    assert changed_mask([1, 2, 3], [1, 2, 3]) == [False] * 3


def test_mask_deletion_and_context():
    assert changed_mask([1, 2, 3, 4], [1, 3, 4]) == [True, True, False]   # tokens around the cut
    assert changed_mask([1, 2, 3, 4, 5], [1, 2, 9, 4, 5], context=1) == [False, True, True, True, False]


def test_diff_labels_ignore_prompt_and_unchanged():
    ids, labels = diff_labels([100, 101], [1, 9, 3, 0], [1, 2, 3, 0])
    assert ids == [100, 101, 1, 9, 3, 0]
    assert labels == [IGNORE, IGNORE, IGNORE, 9, IGNORE, 0]   # eos kept
    assert changed_fraction([1, 2, 3, 0], [1, 9, 3, 0]) == 0.25


def test_analyse_counts_outcomes_and_never_trains_on_eval():
    rows = [_row(1, True, False, first_pass=True), _row(2, True, True), _row(3, False, True, "test-fail"),
            _row(4, False, True, "type-error")]
    s, pairs = rp.analyse({"runA": rows, "runB": rows[:2]}, {})
    a = s["runs"]["runA"]
    assert (a["repair_triggered"], a["fixed"], a["compiles_only"], a["still_broken"]) == (3, 1, 1, 1)
    assert a["rescue_rate"] == round(1 / 3, 3) and a["tsc_fix_rate"] == round(2 / 3, 3)
    assert s["tasks_fixed_in_every_run"] == ["ts-02"]
    assert s["trainable_pairs"] == 0 and all(not p["trainable"] for p in pairs)
    assert pairs[0]["draft_code"] == DRAFT and pairs[0]["changed_lines"] == 1
    assert "| runA | 2/4 | 1 | 3 | 1 | 1 | 1 |" in rp.table(s)


def test_cli_writes_pairs(tmp_path):
    f = tmp_path / "run.jsonl"
    f.write_text("\n".join(json.dumps(_row(i, i % 2 == 0, True, None if i % 2 == 0 else "type-error")) for i in range(6)))
    out = tmp_path / "pairs.jsonl"
    s = rp.main([str(f), "--pairs-out", str(out)])
    assert s["pairs_fixed"] == 3 and len(out.read_text().splitlines()) == 6
