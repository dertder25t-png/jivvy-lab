#!/usr/bin/env python3
"""Stage 1 cold-start SFT (QLoRA) for contract_drift_v1.  Gentle warm-up, NOT memorisation.

Data: results/train_sft_v1.jsonl (TRL prompt/completion format, built by export_sft.py from train_tasks/ only).
Loss is computed on the assistant completion only (completion_only_loss=True).
Saves one adapter per epoch: <output-dir>/epoch_1, epoch_2, epoch_3 (pick the epoch that lands ~14-18/24
tasks in the 1-3/4 band on the re-screen). Resumable: re-run the same command and it continues from the
newest <output-dir>/checkpoint-*.  `--dry-run` loads data + tokenizer only (no GPU, no model weights).

Usage:
  python train_sft_coldstart.py --dry-run
  python train_sft_coldstart.py --output-dir ../../data/adapters/sft_coldstart_v1
Run with the repo-root .venv (torch ROCm, bitsandbytes, peft, trl).
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DATA = HERE / "results" / "train_sft_v1.jsonl"
DEFAULT_OUT = HERE.parents[1] / "data" / "adapters" / "sft_coldstart_v1"
# Gemma 4 is multimodal: keep LoRA off the vision/audio towers.
NON_TEXT_REGEX = r".*(vision|audio|image|multi_modal|multimodal|embed_vision|embed_audio).*"


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="google/gemma-4-12B-it", help="HF id (from local cache) or local dir")
    ap.add_argument("--data", default=str(DEFAULT_DATA))
    ap.add_argument("--output-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--max-seq-length", type=int, default=8192)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--batch-size", type=int, default=1)
    ap.add_argument("--grad-accum", type=int, default=4)
    ap.add_argument("--lora-r", type=int, default=16)
    ap.add_argument("--lora-alpha", type=int, default=32)
    ap.add_argument("--lora-dropout", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-resume", action="store_true", help="ignore existing checkpoints and start fresh")
    ap.add_argument("--allow-download", action="store_true", help="allow Hub downloads (default: local cache only)")
    ap.add_argument("--smoke-longest", type=int, default=0, help="train only on the N longest rows (VRAM smoke test)")
    ap.add_argument("--dry-run", action="store_true", help="validate data + tokenization + config; no GPU, no weights")
    return ap.parse_args()


def load_rows(path: str) -> list[dict]:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    for r in rows:
        assert r["prompt"] and r["completion"], f"{r.get('task')}: empty prompt/completion"
        assert not str(r["task"]).startswith("t"), f"held-out task leaked into SFT data: {r['task']}"
    return rows


def render(tok, r: dict) -> tuple[str, str]:
    """(prompt_text, completion_text) rendered exactly as inference sees them: the generation prompt (incl. Gemma's
    empty thought channel) is the prompt; the completion is the answer plus the end-of-turn marker. The text carries
    its own <bos> (this tokenizer does not add one)."""
    ptxt = tok.apply_chat_template(r["prompt"], add_generation_prompt=True, tokenize=False)
    full = tok.apply_chat_template(r["prompt"] + r["completion"], tokenize=False)
    ctxt = full.split("<|turn>model\n")[-1]  # "<answer><turn|>\n"
    assert ctxt.startswith(r["completion"][0]["content"][:50]), "unexpected chat template shape"
    return ptxt, ctxt


def pctl(xs: list[int], q: float) -> int:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]


def dry_run(a: argparse.Namespace, rows: list[dict]) -> int:
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(a.model, local_files_only=not a.allow_download)
    stats, bad = [], []
    for r in rows:
        ptxt, ctxt = render(tok, r)
        pi = tok(ptxt)["input_ids"]
        if pi[0] != tok.bos_token_id or tok.bos_token_id in pi[1:]:
            bad.append(f"{r['task']}: expected exactly one BOS at position 0, got {pi[:3]}")
        p = len(pi)
        t = p + len(tok(ctxt, add_special_tokens=False)["input_ids"])
        stats.append((r["task"], p, t - p, t))
    print(f"dataset: {len(rows)} rows from {a.data}")
    for name, i in (("prompt", 1), ("completion", 2), ("total", 3)):
        v = [s[i] for s in stats]
        print(f"  {name:10} min={min(v)} median={int(statistics.median(v))} p95={pctl(v, .95)} max={max(v)}")
    big = [f"{s[0]}={s[3]}" for s in stats if s[3] > 3072]
    print(f"  FLAG >3072 total tokens: {len(big)}/{len(stats)} tasks: {', '.join(big)}")
    over = [s for s in stats if s[3] > a.max_seq_length]
    for s in over:
        bad.append(f"{s[0]}: {s[3]} tokens > --max-seq-length {a.max_seq_length}")
    steps = -(-len(rows) // (a.batch_size * a.grad_accum))
    print(f"plan: {a.epochs} epochs x {steps} optimizer steps (batch {a.batch_size} x accum {a.grad_accum}), "
          f"lr {a.lr}, cosine, warmup ratio 0.1, adapters -> {a.output_dir}/epoch_1..{a.epochs}")
    cfg = build_config(a)
    print(f"SFTConfig OK: completion_only_loss={cfg.completion_only_loss} save_strategy={cfg.save_strategy} "
          f"lr_scheduler={cfg.lr_scheduler_type} warmup_steps={cfg.warmup_steps} (ratio) max_length={cfg.max_length}")
    if bad:
        print("DRY-RUN FAILED:\n  " + "\n  ".join(bad))
        return 1
    print("DRY-RUN OK (no GPU used, no model weights loaded)")
    return 0


def build_config(a: argparse.Namespace):
    from trl import SFTConfig
    return SFTConfig(
        output_dir=a.output_dir, num_train_epochs=a.epochs, learning_rate=a.lr, lr_scheduler_type="cosine",
        warmup_steps=0.1,  # float < 1 = ratio of total steps (transformers 5 replaced warmup_ratio)
        per_device_train_batch_size=a.batch_size, gradient_accumulation_steps=a.grad_accum,
        max_length=a.max_seq_length, completion_only_loss=True, save_strategy="epoch", save_total_limit=None,
        logging_steps=1, bf16=not a.dry_run, optim="paged_adamw_8bit", gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False}, report_to="none", seed=a.seed,
        use_cpu=a.dry_run,
    )


def train(a: argparse.Namespace, rows: list[dict]) -> None:
    if not a.allow_download:
        os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["USE_HUB_KERNELS"] = "NO"  # transformers would otherwise try to fetch kernels (fails offline)
    import torch
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import (AutoConfig, AutoModelForCausalLM, AutoModelForImageTextToText, AutoTokenizer,
                              BitsAndBytesConfig, TrainerCallback)
    from transformers.trainer_utils import get_last_checkpoint
    from trl import SFTTrainer

    if not torch.cuda.is_available():
        raise SystemExit("error: no GPU visible to torch (use --dry-run to validate without one)")
    out = Path(a.output_dir); out.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(a.model, local_files_only=not a.allow_download)
    archs = getattr(AutoConfig.from_pretrained(a.model, local_files_only=not a.allow_download), "architectures", None) or []
    auto_cls = AutoModelForCausalLM if any(x.endswith("ForCausalLM") for x in archs) else AutoModelForImageTextToText
    model = auto_cls.from_pretrained(
        a.model, local_files_only=not a.allow_download, device_map={"": 0}, dtype=torch.bfloat16,
        quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                                               bnb_4bit_compute_dtype=torch.bfloat16, bnb_4bit_use_double_quant=True))
    model.config.use_cache = False
    model.enable_input_require_grads()
    peft_cfg = LoraConfig(r=a.lora_r, lora_alpha=a.lora_alpha, lora_dropout=a.lora_dropout, target_modules="all-linear",
                          exclude_modules=NON_TEXT_REGEX, task_type="CAUSAL_LM")

    import time
    torch.cuda.reset_peak_memory_stats()
    log: list[dict] = []

    class Metrics(TrainerCallback):  # per-step loss / grad norm / step time / peak VRAM
        t0 = None
        def on_step_begin(self, args, state, control, **kw):
            self.t0 = time.time()
        def on_log(self, args, state, control, logs=None, **kw):
            if logs and "loss" in logs:
                row = {"step": state.global_step, "epoch": round(state.epoch or 0, 2), "loss": logs["loss"],
                       "grad_norm": logs.get("grad_norm"), "step_s": round(time.time() - (self.t0 or time.time()), 1),
                       "peak_alloc_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2)}
                log.append(row); print("METRIC", json.dumps(row), flush=True)

    class EpochAdapters(TrainerCallback):  # epoch_1 / epoch_2 / epoch_3: adapter-only dirs for the re-screen
        def on_epoch_end(self, args, state, control, model=None, **kw):
            d = out / f"epoch_{int(round(state.epoch))}"
            model.save_pretrained(d); tok.save_pretrained(d)
            print(f"saved adapter -> {d}", flush=True)

    trainer = SFTTrainer(model=model, args=build_config(a), train_dataset=Dataset.from_list(
        [dict(zip(("prompt", "completion"), render(tok, r))) for r in rows]),
        processing_class=tok, peft_config=peft_cfg, callbacks=[Metrics(), EpochAdapters()])
    trainer.model.print_trainable_parameters()
    last = None if a.no_resume else get_last_checkpoint(str(out))
    print(f"resuming from {last}" if last else "starting fresh", flush=True)
    t0 = time.time()
    trainer.train(resume_from_checkpoint=last)
    summ = {"wall_s": round(time.time() - t0, 1), "peak_alloc_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2),
            "peak_reserved_gb": round(torch.cuda.max_memory_reserved() / 2**30, 2), "log": log}
    (out / "train_metrics.json").write_text(json.dumps(summ, indent=1))
    print("METRICS_JSON:", json.dumps({k: v for k, v in summ.items() if k != "log"}), flush=True)


def main() -> int:
    a = parse_args()
    rows = load_rows(a.data)
    if a.smoke_longest:
        tk = __import__("transformers").AutoTokenizer.from_pretrained(a.model, local_files_only=True)
        rows = sorted(rows, key=lambda r: -sum(len(tk(t)["input_ids"]) for t in render(tk, r)))[:a.smoke_longest]
        print("smoke rows:", [r["task"] for r in rows], flush=True)
    if a.dry_run:
        os.environ["CUDA_VISIBLE_DEVICES"] = ""; os.environ["HIP_VISIBLE_DEVICES"] = ""  # never touch the GPU
        return dry_run(a, rows)
    train(a, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
