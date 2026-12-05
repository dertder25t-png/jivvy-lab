#!/usr/bin/env python3
"""QLoRA smoke test: a few training steps on 8 synthetic tasks, to prove the pipeline fits the GPU.

NF4 4-bit base model, LoRA on text layers only, batch size 1. Only the adapter is saved.
Nothing is downloaded unless --allow-download is given. Ends with `METRICS_JSON: {...}`.
Torch/transformers are imported lazily so `--check-only` runs without them.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import sys
import time
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
TASKS_FILE = ROOT / "research_state" / "qlora_smoke_tasks.jsonl"
EVAL_DIR = ROOT / "coder" / "data" / "eval"
ADAPTER_DIR = ROOT / "coder" / "data" / "adapters" / "qlora_smoke"
EXPECTED_TASKS = 8
SHINGLE = 12  # this many identical consecutive words counts as overlap
LORA_LAYERS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
NON_TEXT = ("vision", "visual", "audio", "image", "multi_modal", "multimodal")


def load_tasks() -> list[dict[str, str]]:
    tasks = [json.loads(line) for line in TASKS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    if len(tasks) != EXPECTED_TASKS or len({t["id"] for t in tasks}) != EXPECTED_TASKS:
        raise SystemExit(f"error: expected {EXPECTED_TASKS} tasks with unique ids in {TASKS_FILE}")
    if any(not t.get("prompt") or not t.get("completion") for t in tasks):
        raise SystemExit("error: every task needs a prompt and a completion")
    return tasks


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _shingles(text: str) -> set[tuple[str, ...]]:
    w = _words(text)
    if not w:
        return set()
    return {tuple(w[i : i + SHINGLE]) for i in range(max(1, len(w) - SHINGLE + 1))}


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def check_overlap(tasks: list[dict[str, str]]) -> dict[str, int]:
    """Abort if any training id or text also appears in the eval set. Eval text is only compared, never kept."""
    index = EVAL_DIR / "tasks.jsonl"
    if not index.is_file():
        raise SystemExit(f"error: {index} not found; cannot prove there is no eval overlap")
    eval_ids: set[str] = set()
    eval_texts: list[str] = []
    for line in index.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            eval_ids.add(str(row["id"]).lower())
            eval_texts.extend(_strings(row))
    for path in sorted((EVAL_DIR / "tasks").rglob("*")):
        if path.is_file() and not path.is_symlink() and "node_modules" not in path.parts:
            eval_ids.add(path.relative_to(EVAL_DIR / "tasks").parts[0].lower())
            eval_texts.append(path.read_text(encoding="utf-8", errors="replace"))

    eval_shingles: set[tuple[str, ...]] = set()
    for text in eval_texts:
        eval_shingles |= _shingles(text)
    eval_blob = "\n".join(" " + " ".join(_words(t)) + " " for t in eval_texts)

    problems: list[str] = []
    for task in tasks:
        if task["id"].lower() in eval_ids:
            problems.append(f"{task['id']}: id is also an eval id")
        for field in ("prompt", "completion"):
            joined = " " + " ".join(_words(task[field])) + " "
            if joined in eval_blob or _shingles(task[field]) & eval_shingles:
                problems.append(f"{task['id']}: {field} overlaps eval text")
    if problems:
        raise SystemExit("error: eval overlap, aborting:\n" + "\n".join(problems))
    return {"tasks": len(tasks), "eval_ids": len(eval_ids), "eval_texts": len(eval_texts), "overlaps": 0}


def hash_files(model_dir: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(model_dir.rglob("*")):
        if path.is_file() and ".cache" not in path.relative_to(model_dir).parts:
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                while chunk := handle.read(8 << 20):
                    digest.update(chunk)
            hashes[str(path.relative_to(model_dir))] = digest.hexdigest()
    return hashes


def resolve_model_dir(model: str, allow_download: bool) -> Path:
    if Path(model).is_dir():
        return Path(model).resolve()
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(model, local_files_only=not allow_download))


def encode(tokenizer: Any, task: dict[str, str], seq_len: int) -> tuple[list[int], list[int]]:
    """Return (input_ids, labels). The prompt is masked so only the completion is scored."""
    if getattr(tokenizer, "chat_template", None):
        messages = [{"role": "user", "content": task["prompt"]}]
        prefix = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        full = tokenizer.apply_chat_template(
            messages + [{"role": "assistant", "content": task["completion"]}], tokenize=False
        )
        if not full.startswith(prefix):
            raise SystemExit("error: chat template does not extend the generation prompt")
        prompt_ids = tokenizer(prefix, add_special_tokens=False)["input_ids"]
        ids = tokenizer(full, add_special_tokens=False)["input_ids"]
    else:
        prefix = task["prompt"] + "\n"
        prompt_ids = tokenizer(prefix)["input_ids"]
        ids = tokenizer(prefix + task["completion"])["input_ids"] + [tokenizer.eos_token_id]
    if len(prompt_ids) >= seq_len:
        raise SystemExit(f"error: {task['id']} prompt alone fills --seq-len {seq_len}")
    if len(ids) > seq_len:
        print(f"note: {task['id']} truncated from {len(ids)} to {seq_len} tokens", flush=True)
    ids = ids[:seq_len]
    labels = [-100] * len(prompt_ids) + ids[len(prompt_ids) :]
    return ids, labels


def train(args: argparse.Namespace, tasks: list[dict[str, str]]) -> dict[str, Any]:
    if not args.allow_download:
        os.environ["HF_HUB_OFFLINE"] = "1"
    # RX 6700 XT (gfx1031) needs to present itself as gfx1030; must be set before torch loads.
    os.environ.setdefault("HSA_OVERRIDE_GFX_VERSION", "10.3.0")
    # transformers would otherwise try to fetch GPU kernels from the Hub, which fails offline.
    os.environ["USE_HUB_KERNELS"] = "NO"

    import torch
    from peft import LoraConfig, get_peft_model
    from transformers import AutoConfig, AutoModelForCausalLM, AutoModelForImageTextToText, AutoTokenizer, BitsAndBytesConfig

    if not torch.cuda.is_available():
        raise SystemExit("error: no GPU visible to torch")
    limit = int(args.max_vram_gb * 1024**3)
    total = torch.cuda.get_device_properties(0).total_memory
    torch.cuda.set_per_process_memory_fraction(min(1.0, limit / total), 0)

    def check_vram(where: str) -> float:
        peak = torch.cuda.max_memory_reserved(0)
        if peak > limit:
            raise SystemExit(f"error: VRAM {peak / 1024**3:.2f} GB above {args.max_vram_gb} GB at {where}")
        return peak / 1024**3

    torch.manual_seed(0)
    model_dir = resolve_model_dir(args.model, args.allow_download)
    print(f"hashing base model files in {model_dir}", flush=True)
    before_hashes = hash_files(model_dir)

    dtype = getattr(torch, args.compute_dtype)
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    config = AutoConfig.from_pretrained(model_dir, local_files_only=True)
    architectures = getattr(config, "architectures", None) or []
    auto_class = AutoModelForCausalLM if any(a.endswith("ForCausalLM") for a in architectures) else AutoModelForImageTextToText
    quant = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=dtype,
        bnb_4bit_use_double_quant=True,
    )
    model = auto_class.from_pretrained(
        model_dir, quantization_config=quant, device_map={"": 0}, dtype=dtype, local_files_only=True
    )
    check_vram("model load")

    # peft's prepare_model_for_kbit_training is skipped on purpose: it upcasts embeddings to fp32 (more VRAM).
    for param in model.parameters():
        param.requires_grad = False
    targets = [
        name
        for name, _ in model.named_modules()
        if name.rsplit(".", 1)[-1] in LORA_LAYERS and not any(word in name.lower() for word in NON_TEXT)
    ]
    if not targets:
        raise SystemExit("error: found no text layers for LoRA")
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=args.lora_r, lora_alpha=2 * args.lora_r, target_modules=targets))
    trainable = [p for p in model.parameters() if p.requires_grad]
    print(f"LoRA on {len(targets)} text layers, {sum(p.numel() for p in trainable):,} trainable params", flush=True)

    batches = []
    for task in tasks:
        ids, labels = encode(tokenizer, task, args.seq_len)
        batches.append({
            "input_ids": torch.tensor([ids], device="cuda:0"),
            "attention_mask": torch.ones(1, len(ids), dtype=torch.long, device="cuda:0"),
            "labels": torch.tensor([labels], device="cuda:0"),
        })

    def average_loss() -> float:
        model.eval()
        with torch.no_grad():
            losses = [model(**b).loss.item() for b in batches]
        check_vram("evaluation")
        return sum(losses) / len(losses)

    if args.optimizer == "adamw8bit":
        import bitsandbytes

        optimizer = bitsandbytes.optim.AdamW8bit(trainable, lr=args.lr)
    elif args.optimizer == "sgd":
        optimizer = torch.optim.SGD(trainable, lr=args.lr)
    else:
        optimizer = torch.optim.AdamW(trainable, lr=args.lr)

    loss_before = average_loss()
    print(f"average loss before: {loss_before:.4f}", flush=True)
    model.train()
    step_times: list[float] = []
    peak_gb = check_vram("before training")
    for step in range(args.steps):
        torch.cuda.reset_peak_memory_stats(0)
        start = time.perf_counter()
        optimizer.zero_grad(set_to_none=True)
        loss = model(**batches[step % len(batches)]).loss
        if not torch.isfinite(loss):
            raise SystemExit(f"error: loss is not finite at step {step + 1}")
        loss.backward()
        optimizer.step()
        torch.cuda.synchronize()
        step_times.append(time.perf_counter() - start)
        step_peak = check_vram(f"step {step + 1}")
        peak_gb = max(peak_gb, step_peak)
        print(f"step {step + 1}/{args.steps} loss {loss.item():.4f} time {step_times[-1]:.2f}s "
              f"peak VRAM {step_peak:.2f} GB", flush=True)
    loss_after = average_loss()
    print(f"average loss after: {loss_after:.4f}", flush=True)

    ADAPTER_DIR.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(ADAPTER_DIR, save_embedding_layers=False)
    print(f"adapter saved to {ADAPTER_DIR}", flush=True)
    if hash_files(model_dir) != before_hashes:
        raise SystemExit("error: base model files changed during the run")
    print(f"base model unchanged ({len(before_hashes)} files)", flush=True)

    return {
        "model": args.model,
        "steps": args.steps,
        "seq_len": args.seq_len,
        "optimizer": args.optimizer,
        "loss_before": loss_before,
        "loss_after": loss_after,
        "mean_step_s": sum(step_times) / len(step_times),
        "peak_vram_gb": round(peak_gb, 3),
        "base_unchanged": True,
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", help="local model directory or Hugging Face repo id (trainable, not GGUF)")
    p.add_argument("--steps", type=int, default=10)
    p.add_argument("--seq-len", type=int, default=512)
    p.add_argument("--optimizer", choices=["adamw", "adamw8bit", "sgd"], default="adamw")
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--lora-r", type=int, default=8)
    p.add_argument("--compute-dtype", choices=["bfloat16", "float16"], default="bfloat16")
    p.add_argument("--max-vram-gb", type=float, default=11.5)
    p.add_argument("--allow-download", action="store_true", help="permit downloading the model (large)")
    p.add_argument("--check-only", action="store_true", help="only run the eval overlap check")
    args = p.parse_args()
    if args.steps < 1 or args.seq_len < 2:
        p.error("--steps must be >= 1 and --seq-len >= 2")
    if not args.check_only and not args.model:
        p.error("--model is required unless --check-only is given")

    # Default action: die at once, even in the middle of a long native GPU call.
    signal.signal(signal.SIGTERM, signal.SIG_DFL)

    tasks = load_tasks()
    report = check_overlap(tasks)
    print(f"overlap check passed: {report}", flush=True)
    metrics = report if args.check_only else train(args, tasks)
    print("METRICS_JSON: " + json.dumps(metrics), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
