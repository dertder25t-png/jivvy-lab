import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import expand_tasks as ex  # noqa: E402
import mine_pairs as mp  # noqa: E402
from src import mining  # noqa: E402
from src.config import path  # noqa: E402

EVAL = [{"id": "ts-99-token-bucket-limiter", "title": "Deterministic Token Bucket Rate Limiter", "topic": "typescript",
         "prompt": "Export class TokenBucket that refills tokens at a fixed rate and lets callers take tokens when enough are available.",
         "criteria": ["Refill is computed from an injected clock so tests are deterministic."]}]
OK = {"id": "x-1", "topic": "node", "difficulty": "easy", "kind": "build", "title": "Roman Numerals",
      "prompt": "Export toRoman(n: number): string converting integers 1 to 3999 into Roman numerals.",
      "criteria": ["4 is written IV and 1994 MCMXCIV.", "Out-of-range input throws a RangeError."]}


def test_guard_blocks_concept_text_and_id_overlap():
    g = mining.EvalGuard(EVAL)
    assert g.why(OK) == ""
    assert "concept" in g.why({**OK, "title": "Token Bucket"})
    assert "12-word" in g.why({**OK, "prompt": "Export class TokenBucket that refills tokens at a fixed rate and lets callers take tokens now."})
    assert g.why({**OK, "id": "ts-99-token-bucket-limiter"}) == "id is an eval id"


def test_seed_pool_is_clean_against_the_real_eval():
    seeds = [json.loads(l) for l in path("data/mining/seed_tasks.jsonl").read_text().splitlines()]
    g, d = mining.EvalGuard(), mining.Dedup()
    assert len(seeds) == 60
    assert [s["id"] for s in seeds if g.why(s) or mining.valid(s) or not d.add_if_new(s)] == []


def test_valid_and_parse():
    assert mining.valid(OK) == ""
    assert mining.valid({**OK, "criteria": ["short"]})
    assert mining.parse_tasks('Sure:\n```json\n[{"title": "A"}, 3]\n```') == [{"title": "A"}]
    assert mining.parse_tasks("no json") == []


def test_expand_accepts_new_rejects_dups(tmp_path):
    pool = tmp_path / "pool.jsonl"
    pool.write_text(json.dumps(OK) + "\n")
    new = {"title": "Snake Case Splitter", "prompt": "Export splitSnake(s: string): string[] splitting snake_case identifiers into words.",
           "criteria": ["Leading underscores are ignored.", "Empty input returns an empty array."]}
    reply = json.dumps([new, new, {**new, "title": "Bad", "criteria": []}])
    stats = ex.expand(lambda m: {"text": reply}, 5, 3, 1, random.Random(0), pool, mining.EvalGuard(EVAL), 2, log=lambda *_: None)
    assert stats["accepted"] == 1 and stats["rejected: duplicate"] >= 1 and stats["rejected: need 2-6 criteria"] >= 1
    rows = [json.loads(l) for l in pool.read_text().splitlines()]
    assert len(rows) == 2 and rows[1]["id"].startswith("mine-") and rows[1]["kind"] == "build"


def _stub_chat(texts):
    it = iter(texts)
    return lambda model, msgs, **kw: {"text": next(it), "seconds": 1.0, "finish_reason": "stop"}


def test_mine_one_pair_and_clean():
    compile_alone = lambda t, code, max_lines=15: "solution.ts(1,1): error TS2322: bad" if "BAD" in code else ""  # noqa: E731
    bp, xc = (lambda t: t["prompt"]), (lambda s: s.strip("`\n"))
    rec = mining.mine_one(OK, "m", _stub_chat(["```BAD```", "```good```"]), compile_alone, bp, xc, "sys")
    assert rec["pair"] and rec["trainable"] and rec["fix_code"] == "good" and rec["llm_s"] == 2.0
    rec = mining.mine_one(OK, "m", _stub_chat(["```fine```"]), compile_alone, bp, xc, "sys")
    assert not rec["pair"] and rec["draft_tsc_clean"] and "fix_code" not in rec
    rec = mining.mine_one(OK, "m", _stub_chat(["```BAD```", "```BAD again```"]), compile_alone, bp, xc, "sys")
    assert not rec["pair"] and rec["fix_tsc_clean"] is False


def test_repair_message_matches_eval_source():
    src = path("src/eval.py").read_text()
    assert "Checking your module (strict TypeScript) found:" in src and "Fix these errors. Reply with the full corrected " in src


def test_run_skips_done_and_summary(tmp_path):
    out = tmp_path / "m.jsonl"
    rec = lambda t: dict(id=t["id"], topic=t["topic"], pair=t["id"] == "a", draft_tsc_clean=t["id"] == "b",  # noqa: E731
                         fix_tsc_clean=t["id"] == "a", draft_errors="error TS2322: x", llm_s=1.0)
    tasks = [{**OK, "id": "a"}, {**OK, "id": "b"}]
    mp.run(tasks, out, rec, log=lambda *_: None)
    mp.run(tasks, out, rec, log=lambda *_: None)
    recs = [json.loads(l) for l in out.read_text().splitlines()]
    s = mp.summary(recs)
    assert len(recs) == 2 and s["pairs"] == 1 and s["fire_rate"] == 0.5 and s["top_error_codes"] == {"TS2322": 1}
