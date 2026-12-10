#!/usr/bin/env python3
"""Stage 2 dense-reward GRPO (QLoRA) for contract_drift_v1, starting from BASE google/gemma-4-12B-it
(NOT the Stage-1 SFT adapter: epoch_3 regressed held-out t9).

Data: the 24 train_tasks/ prompts (run_baseline's exact SYSTEM + build_prompt), pre-rendered with the
non-thinking chat template (enable_thinking=False -> empty thought channel). diag_stage1.py verified this
string is token-identical to what llama-server feeds the model at eval time; --dry-run re-checks it against
train_sft_coldstart.render(). Prompts are passed as plain strings, so TRL does not re-apply a template.

Reward: reward_verifier.score(dense=True) on parse_files(completion), 2 verifier threads (timer-based tests
stay stable). Truncated completions score 0 and are loss-masked (mask_truncated_completions=True).
One optimizer step = 1 prompt x 4 generations (micro-batch 1, grad-accum 4) -> 24 steps/epoch.
Saves adapter-only dirs <out>/step_12, step_24, ... (half-epoch + epoch) plus resumable checkpoint-*.

Usage:
  python train_grpo_stage2.py --dry-run                      # local, no GPU: data, template parity, config, rewards
  python train_grpo_stage2.py --smoke-steps 2 --output-dir /content/grpo_smoke   # longest prompt, forced max length
  python train_grpo_stage2.py --epochs 2 --output-dir /content/drive/MyDrive/cdv1/grpo_stage2
Needs: torch+CUDA, bitsandbytes, peft==0.22, trl==1.20, transformers 5.x; node 22 + npm ci in this dir.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from parsing import parse_files  # noqa: E402
from reward_verifier import score  # noqa: E402
from run_baseline import SYSTEM, build_prompt  # noqa: E402

TRAIN_DIR = HERE / "train_tasks"
NON_TEXT_REGEX = r".*(vision|audio|image|multi_modal|multimodal|embed_vision|embed_audio).*"
EOS_IDS = {1, 106, 50, 0}  # gemma-4 generation_config eos (<eos>, <turn|>, ...) + pad
PASS = {"pass", "pass_concise"}


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="google/gemma-4-12B-it")
    ap.add_argument("--output-dir", default=str(HERE.parents[1] / "data" / "adapters" / "grpo_stage2_v1"))
    ap.add_argument("--epochs", type=float, default=2)
    ap.add_argument("--lr", type=float, default=1e-5)
    ap.add_argument("--num-generations", type=int, default=4)
    ap.add_argument("--max-completion-length", type=int, default=2560)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--scale-rewards", default="none", choices=["group", "batch", "none"])
    ap.add_argument("--save-steps", type=int, default=12)
    ap.add_argument("--lora-r", type=int, default=16); ap.add_argument("--lora-alpha", type=int, default=32)
    ap.add_argument("--lora-dropout", type=float, default=0.05)
    ap.add_argument("--verifier-workers", type=int, default=2)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--smoke-steps", type=int, default=0, help="N GRPO steps on the longest prompt, forced max length")
    ap.add_argument("--dry-run", action="store_true", help="no GPU / no weights: data, template, config, reward plumbing")
    ap.add_argument("--allow-download", action="store_true", help="allow HF hub download (first Colab run)")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--tiny-cpu-check", action="store_true",
                    help="1 real GRPO step on CPU with a tiny random Gemma-4-shaped model (tests trainer/reward/callbacks)")
    return ap.parse_args()


# ---------------------------------------------------------------- data
def load_tasks() -> list[dict]:
    rows = []
    for tdir in sorted(TRAIN_DIR.iterdir()):
        if not (tdir / "task.json").exists():
            continue
        task = json.loads((tdir / "task.json").read_text())
        assert not task["id"].startswith("t"), f"held-out task in train pool: {task['id']}"
        rows.append({"task": task["id"], "messages": [{"role": "system", "content": SYSTEM},
                                                      {"role": "user", "content": build_prompt(tdir, task)}]})
    return rows


def render_prompt(tok, messages) -> str:
    return tok.apply_chat_template(messages, add_generation_prompt=True, tokenize=False, enable_thinking=False)


# ---------------------------------------------------------------- reward
class DenseReward:
    """GRPO reward fn: dense verifier reward per completion, + per-step rates via TRL's log_metric hook."""
    __name__ = "dense_verifier"

    def __init__(self, max_len: int, workers: int, log_path: Path | None):
        self.max_len, self.pool = max_len, ThreadPoolExecutor(workers)
        self.log_path, self.lock = log_path, threading.Lock()

    def one(self, task: str, text: str, ids: list[int]):
        truncated = len(ids) >= self.max_len and (not ids or ids[-1] not in EOS_IDS)
        files = parse_files(text)
        r = score(TRAIN_DIR / task, files, completion_tokens=len(ids), timeout_s=40, tsc_timeout_s=30,
                  dense=True, truncated=truncated)
        return r, truncated

    def __call__(self, prompts, completions, completion_ids, task, trainer_state=None, log_metric=None, **kw):
        res = list(self.pool.map(self.one, task, completions, completion_ids))
        rewards = [r.reward for r, _ in res]
        n = max(1, len(res))
        stats = {"pass_rate": sum(r.tier in PASS for r, _ in res) / n,
                 "escape_hatch_rate": sum(r.tier == "any_escape_hatch" for r, _ in res) / n,
                 "truncation_rate": sum(t for _, t in res) / n,
                 "tsc_fail_rate": sum(r.tier == "tsc_fail" for r, _ in res) / n,
                 "verify_s_mean": statistics.mean(r.seconds for r, _ in res)}
        if log_metric:
            for k, v in stats.items():
                log_metric(k, v)
        if self.log_path:
            step = getattr(trainer_state, "global_step", None)
            with self.lock, self.log_path.open("a") as f:
                for t, c, ids, (r, tr) in zip(task, completions, completion_ids, res):
                    f.write(json.dumps({"step": step, "task": t, "reward": r.reward, "tier": r.tier,
                                        "tsc_errors": r.tsc_errors, "vitest": [r.vitest_passed, r.vitest_total],
                                        "tokens": len(ids), "truncated": tr, "completion": c}) + "\n")
        return rewards


# ---------------------------------------------------------------- config
def build_config(a, out: Path, smoke: bool):
    from trl import GRPOConfig
    gen_kwargs = {"min_new_tokens": a.max_completion_length} if smoke else None  # smoke = worst-case VRAM
    return GRPOConfig(
        output_dir=str(out), num_train_epochs=a.epochs, max_steps=a.smoke_steps if smoke else -1,
        learning_rate=a.lr, lr_scheduler_type="cosine", warmup_steps=0.1,  # float <1 = ratio (transformers 5)
        per_device_train_batch_size=1, gradient_accumulation_steps=a.num_generations,
        num_generations=a.num_generations, max_completion_length=a.max_completion_length,
        temperature=a.temperature, top_p=0.95, top_k=64,  # gemma-4 generation_config sampling
        generation_kwargs=gen_kwargs,
        loss_type="dapo", beta=0.0, mask_truncated_completions=True, scale_rewards=a.scale_rewards,
        num_iterations=1, epsilon=0.2,
        gradient_checkpointing=True, gradient_checkpointing_kwargs={"use_reentrant": False},
        bf16=not (a.dry_run or a.tiny_cpu_check), use_cpu=a.dry_run or a.tiny_cpu_check,
        optim="adamw_torch" if a.tiny_cpu_check else "paged_adamw_8bit",
        logging_steps=1, save_strategy="steps", save_steps=a.save_steps, save_total_limit=None,
        report_to="none", seed=a.seed, shuffle_dataset=True, log_completions=False,
    )


def preflight_rewards(rows: list[dict], workers: int) -> list[tuple[str, float, str]]:
    """Score the reference solutions (train_sft_v1 completions) with the dense verifier: every one must pass.
    Proves node/tsc/vitest + parse_files work on this machine before any GPU time is spent."""
    sft = {r["task"]: r["completion"][0]["content"]
           for r in map(json.loads, (HERE / "results" / "train_sft_v1.jsonl").read_text().splitlines())}
    fn = DenseReward(10 ** 9, workers, None)
    tasks = [r["task"] for r in rows]
    res = list(fn.pool.map(lambda t: fn.one(t, sft[t], [7] * 500), tasks))
    return [(t, r.reward, r.tier) for t, (r, _) in zip(tasks, res)]


def dry_run(a, rows) -> int:
    from transformers import AutoTokenizer
    from train_sft_coldstart import render
    tok = AutoTokenizer.from_pretrained(a.model, local_files_only=True)
    ok = True
    sft_rows = {r["task"]: r for r in map(json.loads, (HERE / "results" / "train_sft_v1.jsonl").read_text().splitlines())}
    lens = []
    for r in rows:
        p = render_prompt(tok, r["messages"])
        ids = tok(p, add_special_tokens=False)["input_ids"]
        same = r["task"] in sft_rows and p == render(tok, sft_rows[r["task"]])[0]
        bos_ok = ids[0] == tok.bos_token_id and ids.count(tok.bos_token_id) == 1
        tail_ok = p.endswith("<|turn>model\n<|channel>thought\n<channel|>") and "<|think|>" not in p
        if not (same and bos_ok and tail_ok):
            ok = False
            print(f"  PARITY FAIL {r['task']}: sft_match={same} bos={bos_ok} tail={tail_ok}")
        lens.append((len(ids), r["task"]))
    lens.sort()
    print(f"tasks: {len(rows)}  prompt tokens min/median/max: {lens[0][0]}/{lens[len(lens) // 2][0]}/{lens[-1][0]} "
          f"(longest {lens[-1][1]}); max seq = {lens[-1][0] + a.max_completion_length}")
    print(f"template parity vs SFT render (== llama-server ids, diag_stage1): {'OK all ' + str(len(rows)) if ok else 'FAIL'}")
    cfg = build_config(a, Path("/tmp/grpo_dry"), smoke=False)
    steps_per_epoch = len(rows) * a.num_generations // (cfg.per_device_train_batch_size * cfg.gradient_accumulation_steps)
    print(f"GRPOConfig OK: loss={cfg.loss_type} beta={cfg.beta} mask_trunc={cfg.mask_truncated_completions} "
          f"scale_rewards={cfg.scale_rewards} G={cfg.num_generations} gen_batch={cfg.generation_batch_size} "
          f"steps_per_gen={cfg.steps_per_generation} max_completion={cfg.max_completion_length} T={cfg.temperature} "
          f"top_p={cfg.top_p} top_k={cfg.top_k} lr={cfg.learning_rate} {cfg.lr_scheduler_type} warmup={cfg.warmup_steps} "
          f"optim={cfg.optim} save_steps={cfg.save_steps}")
    print(f"schedule: {steps_per_epoch} optimizer steps/epoch x {a.epochs:g} epochs = "
          f"{int(steps_per_epoch * a.epochs)} steps, {int(steps_per_epoch * a.epochs * a.num_generations)} rollouts; "
          f"adapters at steps {list(range(a.save_steps, int(steps_per_epoch * a.epochs) + 1, a.save_steps))}")
    t0 = time.time()
    pf = preflight_rewards(rows, a.verifier_workers)
    bad = [x for x in pf if x[1] < 1.0]
    print(f"reward preflight (reference solutions, dense): {len(pf) - len(bad)}/{len(pf)} score >=1.0 "
          f"in {time.time() - t0:.0f}s" + (f"  FAILING: {bad}" if bad else ""))
    smoke = max(lens)[1]
    print(f"smoke task (longest prompt): {smoke}")
    return 0 if ok and not bad else 1


# ---------------------------------------------------------------- train
def train(a, rows) -> None:
    if not a.allow_download:
        os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["USE_HUB_KERNELS"] = "NO"
    import torch
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import (AutoConfig, AutoModelForCausalLM, AutoModelForImageTextToText, AutoTokenizer,
                              BitsAndBytesConfig, TrainerCallback)
    from transformers.trainer_utils import get_last_checkpoint
    from trl import GRPOTrainer

    tiny = a.tiny_cpu_check
    if not tiny and not torch.cuda.is_available():
        raise SystemExit("error: no GPU visible to torch (use --dry-run to validate without one)")
    smoke = a.smoke_steps > 0
    out = Path(a.output_dir); out.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(a.model, local_files_only=not a.allow_download)
    tok.padding_side = "left"
    data = [{"prompt": render_prompt(tok, r["messages"]), "task": r["task"]} for r in rows]
    if smoke:
        data = [max(data, key=lambda d: len(tok(d["prompt"], add_special_tokens=False)["input_ids"]))]
        print("smoke task:", data[0]["task"], flush=True)
    t_pf = time.time()
    pf = preflight_rewards(rows, a.verifier_workers)  # all 24, before the model loads
    bad = [x for x in pf if x[1] < 1.0]
    print(f"PREFLIGHT {len(pf) - len(bad)}/{len(pf)} reference solutions >=1.0 in {time.time() - t_pf:.0f}s"
          + (f" FAILING {bad}" if bad else ""), flush=True)
    if bad:
        raise SystemExit("error: a reference solution does not pass the verifier here (node/npm ci?)")

    archs = getattr(AutoConfig.from_pretrained(a.model, local_files_only=not a.allow_download), "architectures", None) or []
    auto_cls = AutoModelForCausalLM if any(x.endswith("ForCausalLM") for x in archs) else AutoModelForImageTextToText
    if tiny:  # random weights, same architecture class + tokenizer, 2 small layers
        d = AutoConfig.from_pretrained(a.model, local_files_only=True).to_dict()
        d["text_config"].update(num_hidden_layers=2, hidden_size=64, intermediate_size=128, num_attention_heads=2,
                                num_key_value_heads=1, head_dim=32, global_head_dim=32,
                                layer_types=["sliding_attention", "full_attention"],
                                per_layer_config={"01": {"head_dim": 32, "num_key_value_heads": 1}})
        cfg = AutoConfig.for_model(**d)
        model = auto_cls.from_config(cfg, dtype=torch.float32)
    else:
        model = auto_cls.from_pretrained(
            a.model, local_files_only=not a.allow_download, device_map={"": 0}, dtype=torch.bfloat16,
            quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                                   bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True))
    model.enable_input_require_grads()
    peft_cfg = LoraConfig(r=a.lora_r, lora_alpha=a.lora_alpha, lora_dropout=a.lora_dropout, target_modules="all-linear",
                          exclude_modules=NON_TEXT_REGEX, task_type="CAUSAL_LM")
    reward = DenseReward(a.max_completion_length, a.verifier_workers, out / "rollouts.jsonl")
    vram = (lambda: 0.0) if tiny else (lambda: round(torch.cuda.max_memory_allocated() / 2**30, 2))
    if not tiny:
        torch.cuda.reset_peak_memory_stats()
    log: list[dict] = []
    timers = {"gen_s": 0.0, "verify_s": 0.0}

    class TimedGRPO(GRPOTrainer):  # wall-time breakdown: generate / verify; backward = step - gen - verify
        def _generate(self, *args, **kw):
            t = time.time()
            try:
                return super()._generate(*args, **kw)
            finally:
                timers["gen_s"] += time.time() - t

        def _calculate_rewards(self, *args, **kw):
            t = time.time()
            try:
                return super()._calculate_rewards(*args, **kw)
            finally:
                timers["verify_s"] += time.time() - t

    class Metrics(TrainerCallback):
        t0 = None
        def on_step_begin(self, args, state, control, **kw):
            self.t0 = self.t0 or time.time()
        def on_log(self, args, state, control, logs=None, **kw):
            if not logs or "loss" not in logs:
                return
            g = lambda *ks: next((logs[k] for k in ks if k in logs), None)  # noqa: E731
            row = {"step": state.global_step, "epoch": round(state.epoch or 0, 2), "loss": logs["loss"],
                   "grad_norm": logs.get("grad_norm"), "lr": logs.get("learning_rate"),
                   "reward_mean": g("reward", "rewards/dense_verifier/mean"),
                   "reward_std": g("reward_std", "rewards/dense_verifier/std"),
                   **{k: g(k) for k in ("pass_rate", "escape_hatch_rate", "truncation_rate", "tsc_fail_rate",
                                        "verify_s_mean")},
                   "clipped_ratio": g("completions/clipped_ratio"), "mean_len": g("completions/mean_length"),
                   "step_s": round(time.time() - self.t0, 1),
                   "gen_s": round(timers["gen_s"], 1), "verify_s": round(timers["verify_s"], 1),
                   "train_s": round(time.time() - self.t0 - timers["gen_s"] - timers["verify_s"], 1),
                   "peak_vram_gb": vram()}
            self.t0 = time.time(); timers.update(gen_s=0.0, verify_s=0.0)
            if any(v != v for v in (row["loss"], row["grad_norm"] or 0.0)):  # NaN
                print("NAN_DETECTED", flush=True)
            log.append(row); print("METRIC", json.dumps(row), flush=True)
            with (out / "metrics.jsonl").open("a") as f:
                f.write(json.dumps(row) + "\n")

    class AdapterDirs(TrainerCallback):  # adapter-only dirs for GGUF conversion + held-out eval
        def on_save(self, args, state, control, model=None, **kw):
            d = out / f"step_{state.global_step}"
            model.save_pretrained(d); tok.save_pretrained(d)
            print(f"saved adapter -> {d}", flush=True)

    trainer = TimedGRPO(model=model, reward_funcs=[reward], args=build_config(a, out, smoke),
                          train_dataset=Dataset.from_list(data), processing_class=tok, peft_config=peft_cfg,
                          callbacks=[Metrics(), AdapterDirs()])
    trainer.model.print_trainable_parameters()
    last = None if (a.no_resume or smoke) else get_last_checkpoint(str(out))
    print(f"resuming from {last}" if last else "starting fresh", flush=True)
    t0 = time.time()
    trainer.train(resume_from_checkpoint=last)
    summ = {"wall_s": round(time.time() - t0, 1), "steps": len(log),
            **{f"{k}_mean": round(statistics.mean(r[k] for r in log), 1) for k in ("gen_s", "verify_s", "train_s") if log},
            "step_s_mean": round(statistics.mean(r["step_s"] for r in log), 1) if log else None,
            "peak_alloc_gb": vram(),
            "peak_reserved_gb": 0.0 if tiny else round(torch.cuda.max_memory_reserved() / 2**30, 2), "log": log}
    (out / "train_metrics.json").write_text(json.dumps(summ, indent=1))
    print("METRICS_JSON:", json.dumps({k: v for k, v in summ.items() if k != "log"}), flush=True)


def main() -> int:
    a = parse_args()
    rows = load_tasks()
    if a.dry_run:
        os.environ["CUDA_VISIBLE_DEVICES"] = ""; os.environ["HIP_VISIBLE_DEVICES"] = ""  # never touch the GPU
        return dry_run(a, rows)
    train(a, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
