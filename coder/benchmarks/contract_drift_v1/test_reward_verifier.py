"""Unit tests for reward_verifier using a synthetic task (independent of real tasks)."""
import json
from pathlib import Path

import pytest

import reward_verifier as rv

TYPES = "export interface Step { by: number }\n"
SERVER = ('import { setupServer } from "msw/node";\n'
          "export const server = setupServer();\n")
TEST = '''import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Counter } from "./Counter";

test("increments", async () => {
  const user = userEvent.setup();
  render(<Counter />);
  await user.click(screen.getByRole("button", { name: "inc" }));
  expect(screen.getByText("Count: 1")).toBeInTheDocument();
  await new Promise((r) => setTimeout(r, 300));
});
'''
GOOD = '''import { useState } from "react";
import type { Step } from "./types";
export function Counter() {
  const [n, setN] = useState(0);
  const step: Step = { by: 1 };
  return <div><span>Count: {n}</span><button onClick={() => setN(n + step.by)}>inc</button></div>;
}
'''


def with_mod(body_extra: str = "", head: str = "", click: str = "setN(n + 1);") -> str:
    return f'''import {{ useState }} from "react";
{head}
export function Counter() {{
  const [n, setN] = useState(0);
  const [, setTick] = useState(0);
{body_extra}
  return <div><span>Count: {{n}}</span><button onClick={{() => {{ {click} }}}}>inc</button></div>;
}}
'''


@pytest.fixture
def task(tmp_path: Path) -> Path:
    t = tmp_path / "task"
    (t / "starter/src/mocks").mkdir(parents=True)
    (t / "task.json").write_text(json.dumps({
        "id": "synthetic", "editable": ["src/Counter.tsx"],
        "fixed": ["src/Counter.test.tsx", "src/mocks/server.ts", "src/types.ts"], "target_tokens": 200}))
    (t / "starter/src/types.ts").write_text(TYPES)
    (t / "starter/src/mocks/server.ts").write_text(SERVER)
    (t / "starter/src/Counter.test.tsx").write_text(TEST)
    (t / "starter/src/Counter.tsx").write_text("export function Counter() { return null; }\n")
    return t


def run(task, code, **kw):
    kw.setdefault("timeout_s", 30)
    return rv.score(task, {"src/Counter.tsx": code}, **kw)


def test_correct_is_one(task):
    r = run(task, GOOD)
    assert (r.reward, r.tier, r.tsc_ok, r.vitest_ok) == (1.0, "pass", True, True), r.detail
    assert not r.act_warning and not r.timeout


def test_concise_bonus_and_over_target(task):
    assert run(task, GOOD, completion_tokens=100).reward == pytest.approx(1.1)
    assert run(task, GOOD, completion_tokens=500).reward == 1.0


def test_ignored_paths_and_fixed_files_protected(task):
    r = rv.score(task, {"src/Counter.tsx": GOOD, "src/Counter.test.tsx": "garbage ((", "src/evil.ts": "x"}, timeout_s=30)
    assert r.reward == 1.0, r.detail
    assert sorted(r.ignored_paths) == ["src/Counter.test.tsx", "src/evil.ts"]


def test_type_error_is_tsc_fail(task):
    r = run(task, GOOD.replace("by: 1", 'by: "1"'))
    assert (r.reward, r.tier, r.tsc_ok) == (0.0, "tsc_fail", False)


@pytest.mark.parametrize("snippet", [
    "const x = n as any;", "// @ts-ignore\nconst y: number = 'a';", "const z: any = 1;",
    "const w = <any>n;", "const a: any[] = [];", "const p: Promise<any> = Promise.resolve(1);",
    "// @ts-expect-error\nconst q: number = 'a';"])
def test_escape_hatches(task, snippet):
    r = run(task, GOOD + "\n" + snippet + "\n")
    assert (r.reward, r.tier) == (0.0, "any_escape_hatch")
    assert r.escape_hatch


def test_act_warning(task):
    code = with_mod(click="setN(n + 1); setTimeout(() => setTick((t) => t + 1), 100);")
    r = run(task, code)
    assert r.reward == 0.25 and r.tsc_ok and r.act_warning, (r.tier, r.detail)
    assert r.tier in ("act_warning", "vitest_fail")


def test_vitest_fail(task):
    r = run(task, GOOD.replace("n + step.by", "n + 2"))
    assert (r.reward, r.tier) == (0.25, "vitest_fail")


def test_hung_render_times_out(task):
    code = with_mod(body_extra="  while (true) {}\n")
    r = run(task, code, timeout_s=8)
    assert r.timeout and r.tier == "timeout" and r.reward == 0.25 and r.seconds < 25


def test_tsc_timeout(task):
    r = run(task, GOOD, tsc_timeout_s=0.01)
    assert r.timeout and r.reward == 0.0


def test_tempdir_cleaned(task, tmp_path, monkeypatch):
    import tempfile
    made = []
    orig = tempfile.mkdtemp
    monkeypatch.setattr(tempfile, "mkdtemp", lambda *a, **k: made.append(orig(*a, **k)) or made[-1])
    run(task, GOOD.replace("by: 1", 'by: "1"'))
    assert made and not Path(made[0]).exists()


# ---------------------------------------------------------------- dense=True (GRPO training reward)
DENSE_TEST = '''import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Counter } from "./Counter";

test("starts at zero", () => {
  render(<Counter />);
  expect(screen.getByText("Count: 0")).toBeInTheDocument();
});

test("has an inc button", () => {
  render(<Counter />);
  expect(screen.getByRole("button", { name: "inc" })).toBeInTheDocument();
});

test("increments", async () => {
  const user = userEvent.setup();
  render(<Counter />);
  await user.click(screen.getByRole("button", { name: "inc" }));
  expect(screen.getByText("Count: 1")).toBeInTheDocument();
});
'''


@pytest.fixture
def dtask(task: Path) -> Path:
    (task / "starter/src/Counter.test.tsx").write_text(DENSE_TEST)
    return task


def drun(task, code, **kw):
    kw.setdefault("timeout_s", 30)
    return rv.score(task, {"src/Counter.tsx": code}, dense=True, **kw)


def with_tsc_errors(n: int) -> str:
    return GOOD + "".join(f'export const e{i}: number = "x";\n' for i in range(n))


def test_dense_fewer_tsc_errors_strictly_better(dtask):
    r1, r3, r8 = (drun(dtask, with_tsc_errors(n)) for n in (1, 3, 8))
    assert (r1.tsc_errors, r3.tsc_errors, r8.tsc_errors) == (1, 3, 8), (r1.detail, r3.detail, r8.detail)
    hatch = drun(dtask, with_tsc_errors(1) + "const z: any = 1;\n")
    trunc = drun(dtask, with_tsc_errors(1), truncated=True)
    assert r1.reward > r3.reward > r8.reward > hatch.reward == trunc.reward == 0.0
    assert (r1.reward, r3.reward, r8.reward) == (pytest.approx(0.12), pytest.approx(0.072), pytest.approx(0.036))
    assert (hatch.tier, trunc.tier) == ("any_escape_hatch", "truncated")
    assert r1.reward < 0.25  # any compiling solution beats every tsc failure


def test_dense_missing_editable_file_and_parse_fail_are_zero(dtask):
    tj = dtask / "task.json"
    t = json.loads(tj.read_text()); t["editable"].append("src/extra.ts"); tj.write_text(json.dumps(t))
    r = drun(dtask, GOOD)
    assert (r.reward, r.tier, r.missing_files) == (0.0, "missing_file", ["src/extra.ts"])
    p = rv.score(dtask, {}, dense=True)
    assert (p.reward, p.tier) == (0.0, "parse_fail")


def test_dense_partial_vitest_between_stub_and_pass(dtask):
    stub = drun(dtask, "export function Counter() { return <div>nothing</div>; }\n")
    partial = drun(dtask, GOOD.replace("n + step.by", "n + 2"))  # 2 of 3 tests pass
    full = drun(dtask, GOOD)
    assert (stub.reward, stub.tier, stub.vitest_passed) == (0.25, "vitest_fail", 0), stub.detail
    assert (partial.vitest_passed, partial.vitest_total, partial.tier) == (2, 3, "vitest_partial"), partial.detail
    assert 0.25 < partial.reward < 1.0 and partial.reward == pytest.approx(0.25 + 0.5 * 2 / 3, abs=1e-4)
    assert (full.reward, full.tier, full.vitest_total) == (1.0, "pass", 3)
    assert drun(dtask, GOOD, completion_tokens=100).reward == pytest.approx(1.1)


def test_dense_act_warning_capped(task):
    code = with_mod(click="setN(n + 1); setTimeout(() => setTick((t) => t + 1), 100);")
    r = drun(task, code)
    assert r.reward == 0.25 and r.act_warning and r.tier == "act_warning", (r.tier, r.detail)


def test_dense_timeouts_zero(task):
    assert drun(task, GOOD, tsc_timeout_s=0.01).reward == 0.0
    r = drun(task, with_mod(body_extra="  while (true) {}\n"), timeout_s=8)
    assert r.timeout and r.reward == 0.0


def test_default_mode_unchanged_by_dense_fields(task):
    r = run(task, GOOD.replace("by: 1", 'by: "1"'))
    assert (r.reward, r.tier, r.tsc_errors, r.vitest_total) == (0.0, "tsc_fail", 0, 0)
