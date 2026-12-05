"""Offline harness equivalence check (no LLM, no GPU): score the frozen candidates with the CURRENT self-test harness and
save per-test results + the picker's choice, then compare two saves.

  python tools/harness_equiv.py save out.json [--only ts-01,react-]    # 100 tasks x 4 frozen candidates x suites a,b
  python tools/harness_equiv.py compare old.json new.json

Diagnostic only. Frozen candidates/suites are inputs; hidden results are only read from data/frozen meta to report picked-passes.
A difference between two saves is "explained" when the new run shows an sc-skip failure (skip rule) or a watchdog kill / hung file
(either save); anything else is reported as UNEXPLAINED.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import guard  # noqa: E402

guard.ensure_capped()
from src import eval as ev, tdd  # noqa: E402

FQ = ROOT / "data/frozen"


def rd(p: Path) -> str:
    return p.read_text() if p.exists() else ""


def score_task(t):
    q = FQ / t["id"]
    type_only, hook = tdd.is_type_only(t), tdd.is_hook_task(t)
    codes = [rd(q / f"cand{i}{ev.ext(t)}") for i in range(4)]
    suites = {s: tdd.parse_suite(rd(q / f"suite_{s}.raw.txt"), type_only, hook) for s in tdd.SUITES}
    t0 = time.time()
    bs = tdd.batch_score(t, codes, suites, type_only)
    if bs is not None:
        res, counts, lines, st = bs["res"], bs["counts"], bs["tsc_lines"], bs.get("selftest") or {}
    else:
        res, counts, lines, _ = tdd._score_old(t, codes, suites, type_only, False)
        st = {"fallback_old": True}
    secs = time.time() - t0
    sc = tdd.score_tests([{k: v[0] for k, v in r.items()} for r in res])
    tb = lambda j: (lines[j], counts[j]["err"] + counts[j]["warn"], counts[j]["unhandled"], j)  # noqa: E731
    pj, tie = tdd.pick(sc["scores"], tb)
    hidden = [bool(h) for h in json.loads((q / "meta.json").read_text())["cand_hidden"]]
    return dict(id=t["id"], picked=pj, tie=bool(tie), scores=sc["scores"], hidden=hidden, picked_hidden=hidden[pj], secs=round(secs, 2),
                res=[{k: [bool(v[0]), (v[1] or "")[:80]] for k, v in r.items()} for r in res],
                selftest={k: st.get(k) for k in ("batch_timeout", "hung", "t_first", "stall_kill", "unfinished", "rerun")})


def cmd_save(a):
    tasks = ev.load_tasks()
    keys = a.only.split(",") if a.only else None
    out = []
    for t in tasks:
        if t["status"] != "ready" or (keys and not any(t["id"].startswith(k) for k in keys)):
            continue
        r = score_task(t)
        out.append(r)
        print(f"{r['id'][:44]:44} pick {r['picked']} {r['secs']:5.1f}s {r['selftest'].get('batch_timeout')} {r['selftest'].get('hung')}", flush=True)
    Path(a.out).write_text(json.dumps(out))
    print(f"saved {len(out)} tasks; total {sum(r['secs'] for r in out):.0f}s; mean {sum(r['secs'] for r in out) / len(out):.2f}s")


def cmd_compare(a):
    O = {r["id"]: r for r in json.loads(Path(a.old).read_text())}
    N = {r["id"]: r for r in json.loads(Path(a.new).read_text())}
    ids = [i for i in O if i in N]
    diff_tests = unexpl = pick_chg = 0
    rows = []
    for i in ids:
        o, n = O[i], N[i]
        ev_special = bool(o["selftest"].get("batch_timeout") or n["selftest"].get("batch_timeout") or n["selftest"].get("hung"))
        tdiff, explained = 0, True
        for k in range(4):
            for name in set(o["res"][k]) | set(n["res"][k]):
                a_ = o["res"][k].get(name, [False, "(absent)"])
                b_ = n["res"][k].get(name, [False, "(absent)"])
                if a_[0] != b_[0]:
                    tdiff += 1
                    if not ("sc-skip" in b_[1] or ev_special):
                        explained = False
        pc = o["picked"] != n["picked"]
        if tdiff or pc:
            rows.append((i, tdiff, explained, pc, o["picked"], n["picked"], o["picked_hidden"], n["picked_hidden"], ev_special))
        diff_tests += tdiff
        unexpl += (tdiff > 0 and not explained)
        pick_chg += pc
    so, sn = sum(O[i]["secs"] for i in ids), sum(N[i]["secs"] for i in ids)
    print(f"{len(ids)} tasks | old {sum(O[i]['picked_hidden'] for i in ids)} picked-passing, new {sum(N[i]['picked_hidden'] for i in ids)} | "
          f"harness secs {so:.0f} -> {sn:.0f} ({so / len(ids):.2f} -> {sn / len(ids):.2f}/task)")
    print(f"tests whose pass/fail differs: {diff_tests}; tasks with an UNEXPLAINED test difference: {unexpl}; picks changed: {pick_chg}")
    print("| task | tests differ | explained | pick old->new | picked hidden-pass old->new | hang/kill in either |\n|---|---|---|---|---|---|")
    for i, td, ex, pc, po, pn, ho, hn, sp in rows:
        print(f"| {i[:40]} | {td} | {'yes' if ex else '**NO**'} | {po}->{pn}{' (changed)' if pc else ''} | {int(ho)}->{int(hn)} | {sp} |")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("save")
    s.add_argument("out")
    s.add_argument("--only", default="")
    c = sp.add_parser("compare")
    c.add_argument("old")
    c.add_argument("new")
    a = ap.parse_args()
    {"save": cmd_save, "compare": cmd_compare}[a.cmd](a)
