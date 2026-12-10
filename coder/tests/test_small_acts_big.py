"""CPU-only tests for tools/escalation_replay.py and tools/think_delta.py (synthetic rows, no model, no eval text)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import escalation_replay as er  # noqa: E402
import think_delta as td  # noqa: E402


def _plain(i, passed, repaired=False, s=15.0):
    return {"id": f"x-{i}", "passed": passed, "repaired": repaired, "seconds": s}


def _slow(i, passed, base_passed, s=70.0, draft_s=30.0):
    return {"id": f"x-{i}", "passed": passed, "base_passed": base_passed, "seconds": s,
            "calls": [{"kind": "draft", "secs": draft_s - 5}, {"kind": "retry", "secs": 5}, {"kind": "inspect", "secs": 30}]}


def test_replay_counts_cost_and_flips():
    plain = {r["id"]: r for r in [_plain(0, True), _plain(1, False, repaired=True), _plain(2, False), _plain(3, True)]}
    slow = {r["id"]: r for r in [_slow(0, True, True), _slow(1, True, True), _slow(2, True, False), _slow(3, False, False)]}
    res, fired = er.replay(plain, slow, tasks={})          # no tasks -> hazard signal never fires
    assert fired == {"tsc": 1, "hazard": 0, "either": 1}
    assert res["plain"] == dict(passed=2, n=4, s_per_task=15.0, escalated=0, fixed=0, broken=0)
    assert res["always think-inspect"]["passed"] == 3 and res["always think-inspect"]["broken"] == 1
    t = res["tsc -> think"]                                # only x-1 escalates: 15 s plain + 30 s think draft
    assert (t["passed"], t["escalated"], t["fixed"], t["broken"]) == (3, 1, 1, 0)
    assert t["s_per_task"] == round((15 * 4 + 30) / 4, 1)
    assert res["always think"]["passed"] == 2              # x-2 passes only after inspect, x-3 breaks
    assert res["oracle plain|think-inspect (bound)"]["passed"] == 4


def test_think_draft_secs_falls_back_to_seconds():
    assert er.think_draft_secs({"calls": [], "seconds": 12}) == 12.0
    assert er.think_draft_secs(_slow(0, True, True)) == 30.0


def _mined(**kw):
    row = dict(id="pool-node-00001", topic="node", task={"status": "pool"}, fast_code="export const a = 1\n",
               slow_code="export const a = 2\n", slow_compiles=True, probe_clean=True, verdict="lgtm")
    row.update(kw)
    return row


def test_keep_pair_filters():
    assert td.keep_pair(_mined()) == (True, "kept")
    assert td.keep_pair(_mined(id="node-07-x"))[0] is False                  # eval-like id never trainable
    assert td.keep_pair(_mined(task={"status": "ready"}))[0] is False
    assert td.keep_pair(_mined(slow_compiles=False))[1] == "slow does not compile"
    assert td.keep_pair(_mined(probe_clean=False))[1] == "slow probe crashed"
    assert td.keep_pair(_mined(probe_clean=False), require_probe=False)[0] is True
    assert td.keep_pair(_mined(verdict="rejected"))[1] == "inspect rejected"
    assert td.keep_pair(_mined(slow_code="export const a = 1   \n"))[1] == "same answer"
    assert td.keep_pair(_mined(probe_clean=None))[0] is True                 # type-only task: no probe


def test_pairs_command_writes_trainable_rows(tmp_path):
    mined = tmp_path / "mined.jsonl"
    mined.write_text("\n".join(json.dumps(r) for r in [_mined(), _mined(id="pool-node-2", slow_compiles=False)]))
    out = tmp_path / "pairs.jsonl"

    class A:
        pass
    a = A()
    a.mined, a.out, a.no_probe = str(mined), str(out), False
    td.cmd_pairs(a)
    rows = [json.loads(x) for x in out.read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["trainable"] is True and rows[0]["changed_line_frac"] == 1.0
