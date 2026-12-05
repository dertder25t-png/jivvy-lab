from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F

from ..config import STATE_DIR

BRAIN_CHECKPOINTS_DIR = STATE_DIR / "brain_checkpoints"
BRAIN_CHECKPOINTS_DIR.mkdir(parents=True, exist_ok=True)

# Structured vocabulary for the agent decision-making environment
VOCAB: list[str] = [
    "PAD",
    "OBS:GOAL_NORTH",
    "OBS:GOAL_EAST",
    "OBS:GOAL_SOUTH",
    "OBS:GOAL_WEST",
    "OBS:GOAL_HERE",
    "OBS:HAZARD_NONE",
    "OBS:HAZARD_NORTH",
    "OBS:HAZARD_EAST",
    "OBS:HAZARD_SOUTH",
    "OBS:HAZARD_WEST",
    "ENG:HIGH",
    "ENG:MED",
    "ENG:LOW",
    "MEM:UNSCANNED",
    "MEM:SCANNED",
    "TOOL:IDLE",
    "TOOL:READY",
    "CTX:EARLY",
    "CTX:LATE",
]
TOKEN_TO_ID = {tok: idx for idx, tok in enumerate(VOCAB)}

ACTIONS: list[str] = [
    "MOVE_NORTH",
    "MOVE_EAST",
    "MOVE_SOUTH",
    "MOVE_WEST",
    "SCAN",
    "RECHARGE",
    "ACTIVATE_TOOL",
]
ACTION_TO_ID = {act: idx for idx, act in enumerate(ACTIONS)}


def _oracle_action(tokens: list[str]) -> tuple[int, str]:
    """Deterministic ground-truth policy for training & evaluating the smoke-test agent."""
    tset = set(tokens)
    if "ENG:LOW" in tset:
        return ACTION_TO_ID["RECHARGE"], "Energy is critically low; recharging prevents stall."
    if "MEM:UNSCANNED" in tset and "OBS:GOAL_HERE" not in tset:
        return ACTION_TO_ID["SCAN"], "Area is unscanned; scanning reveals hazards and path."
    if "OBS:GOAL_HERE" in tset:
        if "TOOL:READY" in tset:
            return ACTION_TO_ID["ACTIVATE_TOOL"], "At goal with tool ready; activating completes task."
        return ACTION_TO_ID["SCAN"], "At goal but tool not ready; scanning to prime tool."

    # Navigate toward goal while avoiding immediate hazard
    if "OBS:GOAL_NORTH" in tset and "OBS:HAZARD_NORTH" not in tset:
        return ACTION_TO_ID["MOVE_NORTH"], "Goal is north and north is clear."
    if "OBS:GOAL_EAST" in tset and "OBS:HAZARD_EAST" not in tset:
        return ACTION_TO_ID["MOVE_EAST"], "Goal is east and east is clear."
    if "OBS:GOAL_SOUTH" in tset and "OBS:HAZARD_SOUTH" not in tset:
        return ACTION_TO_ID["MOVE_SOUTH"], "Goal is south and south is clear."
    if "OBS:GOAL_WEST" in tset and "OBS:HAZARD_WEST" not in tset:
        return ACTION_TO_ID["MOVE_WEST"], "Goal is west and west is clear."

    # Detour around hazard
    for cand_dir, haz, act in [
        ("OBS:GOAL_NORTH", "OBS:HAZARD_EAST", "MOVE_EAST"),
        ("OBS:GOAL_EAST", "OBS:HAZARD_SOUTH", "MOVE_SOUTH"),
        ("OBS:GOAL_SOUTH", "OBS:HAZARD_WEST", "MOVE_WEST"),
        ("OBS:GOAL_WEST", "OBS:HAZARD_NORTH", "MOVE_NORTH"),
    ]:
        if cand_dir in tset and haz not in tset:
            return ACTION_TO_ID[act], f"Direct path blocked by hazard; taking safe detour ({act})."

    return ACTION_TO_ID["SCAN"], "Ambiguous hazard layout; scanning for safe route."


def _generate_dataset(num_samples: int, seed: int) -> list[tuple[list[str], int, float, str]]:
    rng = random.Random(seed)
    goals = ["OBS:GOAL_NORTH", "OBS:GOAL_EAST", "OBS:GOAL_SOUTH", "OBS:GOAL_WEST", "OBS:GOAL_HERE"]
    hazards = ["OBS:HAZARD_NONE", "OBS:HAZARD_NORTH", "OBS:HAZARD_EAST", "OBS:HAZARD_SOUTH", "OBS:HAZARD_WEST"]
    energies = ["ENG:HIGH", "ENG:MED", "ENG:LOW"]
    memories = ["MEM:UNSCANNED", "MEM:SCANNED"]
    tools = ["TOOL:IDLE", "TOOL:READY"]
    ctxs = ["CTX:EARLY", "CTX:LATE"]

    samples: list[tuple[list[str], int, float, str]] = []
    for _ in range(num_samples):
        tokens = [
            rng.choice(goals),
            rng.choice(hazards),
            rng.choice(energies),
            rng.choice(memories),
            rng.choice(tools),
            rng.choice(ctxs),
        ]
        act_id, reason = _oracle_action(tokens)
        # Target value estimate in [-1, 1]
        val = 0.85 if "OBS:GOAL_HERE" in tokens else (0.15 if "ENG:LOW" in tokens else 0.55)
        if "OBS:HAZARD_NONE" not in tokens:
            val -= 0.15
        samples.append((tokens, act_id, val, reason))
    return samples


class TinyAttentionBlock(nn.Module):
    def __init__(self, d_model: int, n_heads: int) -> None:
        super().__init__()
        self.d_model = d_model
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.qkv = nn.Linear(d_model, d_model * 3)
        self.proj = nn.Linear(d_model, d_model)
        self.norm1 = nn.LayerNorm(d_model)
        self.mlp = nn.Sequential(
            nn.Linear(d_model, d_model * 2),
            nn.GELU(),
            nn.Linear(d_model * 2, d_model),
        )
        self.norm2 = nn.LayerNorm(d_model)
        self.last_attn_weights: torch.Tensor | None = None
        self.last_attn_out: torch.Tensor | None = None
        self.last_mlp_out: torch.Tensor | None = None

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        b, s, d = x.shape
        h = self.norm1(x)
        qkv = self.qkv(h).view(b, s, 3, self.n_heads, self.head_dim).permute(2, 0, 3, 1, 4)
        q, k, v = qkv[0], qkv[1], qkv[2]
        scores = torch.matmul(q, k.transpose(-2, -1)) / math.sqrt(self.head_dim)
        attn = F.softmax(scores, dim=-1)
        self.last_attn_weights = attn.detach()
        out = torch.matmul(attn, v).transpose(1, 2).contiguous().view(b, s, d)
        out = self.proj(out)
        self.last_attn_out = out.detach()
        x = x + out

        mlp_out = self.mlp(self.norm2(x))
        self.last_mlp_out = mlp_out.detach()
        x = x + mlp_out
        return x


class TinyDecisionTransformer(nn.Module):
    """Small interpretable policy-value Transformer for agent brain visualization."""

    def __init__(self, vocab_size: int = len(VOCAB), d_model: int = 32, n_heads: int = 4, n_actions: int = len(ACTIONS)) -> None:
        super().__init__()
        self.d_model = d_model
        self.n_heads = n_heads
        self.embed = nn.Embedding(vocab_size, d_model)
        self.pos_embed = nn.Parameter(torch.zeros(1, 8, d_model))
        self.block_0 = TinyAttentionBlock(d_model, n_heads)
        self.block_1 = TinyAttentionBlock(d_model, n_heads)
        self.norm_final = nn.LayerNorm(d_model)
        self.policy_head = nn.Linear(d_model, n_actions)
        self.value_head = nn.Linear(d_model, 1)

    def forward_with_embeds(self, emb: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, dict[str, torch.Tensor]]:
        s = emb.shape[1]
        x = emb + self.pos_embed[:, :s, :]
        x0 = self.block_0(x)
        x1 = self.block_1(x0)
        pooled = self.norm_final(x1).mean(dim=1)
        logits = self.policy_head(pooled)
        value = torch.tanh(self.value_head(pooled)).squeeze(-1)
        acts = {
            "embed": emb.detach(),
            "attn_0": self.block_0.last_attn_out if self.block_0.last_attn_out is not None else x0.detach(),
            "mlp_0": self.block_0.last_mlp_out if self.block_0.last_mlp_out is not None else x0.detach(),
            "attn_1": self.block_1.last_attn_out if self.block_1.last_attn_out is not None else x1.detach(),
            "mlp_1": self.block_1.last_mlp_out if self.block_1.last_mlp_out is not None else x1.detach(),
            "policy_head": logits.detach(),
            "value_head": value.detach(),
        }
        return logits, value, acts

    def forward(self, token_ids: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor, dict[str, torch.Tensor]]:
        emb = self.embed(token_ids)
        return self.forward_with_embeds(emb)


def _summarize_tensor(name: str, t: torch.Tensor) -> dict[str, Any]:
    flat = t.float().reshape(-1)
    if flat.numel() == 0:
        return {"name": name, "mean": 0.0, "std": 0.0, "l2_norm": 0.0, "sparsity": 0.0, "histogram": [], "top_neurons": []}
    mean = float(flat.mean().item())
    std = float(flat.std(unbiased=False).item())
    l2_norm = float(torch.linalg.vector_norm(flat).item())
    sparsity = float((flat.abs() < 0.05).float().mean().item())

    # 12-bin histogram normalized to [0, 1]
    min_v = float(flat.min().item())
    max_v = float(flat.max().item())
    if max_v - min_v < 1e-6:
        hist_vals = [1.0 if i == 6 else 0.0 for i in range(12)]
    else:
        hist = torch.histc(flat, bins=12, min=min_v, max=max_v)
        m = float(hist.max().item()) or 1.0
        hist_vals = [round(float(v / m), 3) for v in hist.tolist()]

    # Top 8 neuron magnitudes (averaged over sequence if needed)
    if t.dim() >= 2:
        neuron_vec = t.float().reshape(-1, t.shape[-1]).mean(dim=0)
    else:
        neuron_vec = flat
    top_k = min(8, neuron_vec.numel())
    top_vals = [round(float(v), 4) for v in neuron_vec[:top_k].tolist()]

    return {
        "name": name,
        "mean": round(mean, 4),
        "std": round(std, 4),
        "l2_norm": round(l2_norm, 4),
        "sparsity": round(sparsity, 4),
        "histogram": hist_vals,
        "top_neurons": top_vals,
    }


def _build_narrative(
    *,
    tokens: list[str],
    chosen_action: str,
    target_action: str | None,
    probs: dict[str, float],
    entropy: float,
    logit_margin: float,
    value_est: float,
    saliency: dict[str, float],
    attn_layers: dict[str, list[list[list[float]]]],
) -> str:
    sorted_probs = sorted(probs.items(), key=lambda kv: kv[1], reverse=True)
    top_act, top_p = sorted_probs[0]
    runner_act, runner_p = sorted_probs[1] if len(sorted_probs) > 1 else (top_act, 0.0)

    max_entropy = math.log(len(ACTIONS))
    conf_ratio = max(0.0, 1.0 - (entropy / max_entropy))
    conf_label = "High confidence" if conf_ratio >= 0.65 else ("Moderate confidence" if conf_ratio >= 0.35 else "Uncertain / exploring")

    top_sal = sorted(saliency.items(), key=lambda kv: kv[1], reverse=True)
    driver_tok, driver_score = top_sal[0] if top_sal else ("none", 0.0)

    # Find strongest attention focus in layer_1 across heads
    best_head = 0
    best_tok = tokens[0] if tokens else ""
    best_weight = -1.0
    l1 = attn_layers.get("layer_1", [])
    for h_idx, mat in enumerate(l1):
        # Average attention received by each key token
        if not mat:
            continue
        col_means = [sum(row[j] for row in mat) / len(mat) for j in range(len(mat[0]))]
        for j, w in enumerate(col_means):
            if w > best_weight and j < len(tokens):
                best_weight = w
                best_head = h_idx
                best_tok = tokens[j]

    match_note = ""
    if target_action is not None:
        match_note = " Matches oracle policy." if chosen_action == target_action else f" Diverges from oracle ({target_action})."

    return (
        f"{conf_label} ({top_p * 100:.1f}% on {top_act} vs {runner_p * 100:.1f}% on {runner_act}, "
        f"margin +{logit_margin:.2f}, value {value_est:+.2f}). "
        f"Gradient saliency identifies '{driver_tok}' ({driver_score * 100:.0f}%) as the primary decision driver, "
        f"while Layer 1 Head {best_head} attended most strongly to '{best_tok}' ({best_weight * 100:.0f}%).{match_note}"
    )


def inspect_single_decision(
    model: TinyDecisionTransformer,
    tokens: list[str],
    *,
    step_idx: int = 0,
    target_action: str | None = None,
    oracle_reason: str = "",
) -> dict[str, Any]:
    """Run a single forward + autograd saliency pass and extract full brain telemetry."""
    model.eval()
    device = next(model.parameters()).device
    token_ids = torch.tensor([[TOKEN_TO_ID.get(t, 0) for t in tokens]], dtype=torch.long, device=device)

    emb = model.embed(token_ids).detach().requires_grad_(True)
    logits, value, acts = model.forward_with_embeds(emb)
    probs_t = F.softmax(logits[0], dim=-1)
    chosen_id = int(torch.argmax(probs_t).item())
    chosen_action = ACTIONS[chosen_id]

    # Gradient-based token saliency w.r.t. chosen action logit
    model.zero_grad(set_to_none=True)
    logits[0, chosen_id].backward()
    grad = emb.grad[0].detach().abs().sum(dim=-1)  # (seq_len,)
    grad_max = float(grad.max().item()) or 1.0
    saliency = {
        tok: round(float(grad[i].item() / grad_max), 4)
        for i, tok in enumerate(tokens)
    }

    probs_list = [float(p) for p in probs_t.detach().tolist()]
    logits_list = [float(l) for l in logits[0].detach().tolist()]
    action_probs = {ACTIONS[i]: round(probs_list[i], 4) for i in range(len(ACTIONS))}
    action_logits = {ACTIONS[i]: round(logits_list[i], 4) for i in range(len(ACTIONS))}

    sorted_logits = sorted(logits_list, reverse=True)
    logit_margin = round(sorted_logits[0] - sorted_logits[1], 4) if len(sorted_logits) > 1 else 0.0
    entropy = round(float(-(probs_t * torch.log(probs_t.clamp(min=1e-9))).sum().item()), 4)
    value_est = round(float(value[0].item()), 4)

    attn_layers = {
        "layer_0": [
            [[round(float(v), 4) for v in row] for row in head]
            for head in model.block_0.last_attn_weights[0].tolist()
        ]
        if model.block_0.last_attn_weights is not None
        else [],
        "layer_1": [
            [[round(float(v), 4) for v in row] for row in head]
            for head in model.block_1.last_attn_weights[0].tolist()
        ]
        if model.block_1.last_attn_weights is not None
        else [],
    }

    layers = [_summarize_tensor(name, tensor) for name, tensor in acts.items()]
    narrative = _build_narrative(
        tokens=tokens,
        chosen_action=chosen_action,
        target_action=target_action,
        probs=action_probs,
        entropy=entropy,
        logit_margin=logit_margin,
        value_est=value_est,
        saliency=saliency,
        attn_layers=attn_layers,
    )

    return {
        "step": step_idx,
        "tokens": tokens,
        "chosen_action": chosen_action,
        "target_action": target_action,
        "correct": chosen_action == target_action if target_action is not None else None,
        "oracle_reason": oracle_reason,
        "value_estimate": value_est,
        "entropy": entropy,
        "logit_margin": logit_margin,
        "action_probs": action_probs,
        "action_logits": action_logits,
        "token_saliency": saliency,
        "attention": attn_layers,
        "layers": layers,
        "narrative": narrative,
    }


def run_brain_smoke_test(
    *,
    title: str = "TinyDecisionTransformer Smoke Test",
    epochs: int = 18,
    d_model: int = 32,
    seed: int = 42,
    session_id: int | None = None,
) -> dict[str, Any]:
    """Train a small PyTorch agent model and capture its complete thinking trace."""
    torch.manual_seed(seed)
    random.seed(seed)

    epochs = max(4, min(60, int(epochs)))
    d_model = 32 if d_model not in (16, 32, 64) else d_model
    n_heads = 4

    device = torch.device("cpu")
    model = TinyDecisionTransformer(vocab_size=len(VOCAB), d_model=d_model, n_heads=n_heads).to(device)
    params_count = sum(p.numel() for p in model.parameters())
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.015, weight_decay=1e-4)

    train_data = _generate_dataset(240, seed)
    eval_scenarios = _generate_dataset(10, seed + 999)

    train_ids = torch.tensor([[TOKEN_TO_ID[t] for t in s[0]] for s in train_data], dtype=torch.long, device=device)
    train_acts = torch.tensor([s[1] for s in train_data], dtype=torch.long, device=device)
    train_vals = torch.tensor([s[2] for s in train_data], dtype=torch.float32, device=device)

    training_curve: list[dict[str, Any]] = []
    for epoch in range(1, epochs + 1):
        model.train()
        optimizer.zero_grad()
        logits, values, _ = model(train_ids)
        policy_loss = F.cross_entropy(logits, train_acts)
        value_loss = F.mse_loss(values, train_vals)
        loss = policy_loss + 0.4 * value_loss
        loss.backward()

        total_grad_norm = 0.0
        for p in model.parameters():
            if p.grad is not None:
                total_grad_norm += float(p.grad.detach().pow(2).sum().item())
        total_grad_norm = math.sqrt(total_grad_norm)
        optimizer.step()

        with torch.no_grad():
            probs = F.softmax(logits, dim=-1)
            preds = torch.argmax(probs, dim=-1)
            acc = float((preds == train_acts).float().mean().item())
            ent = float(-(probs * torch.log(probs.clamp(min=1e-9))).sum(dim=-1).mean().item())

        training_curve.append({
            "epoch": epoch,
            "loss": round(float(loss.item()), 4),
            "policy_loss": round(float(policy_loss.item()), 4),
            "value_loss": round(float(value_loss.item()), 4),
            "accuracy": round(acc, 4),
            "entropy": round(ent, 4),
            "grad_norm": round(total_grad_norm, 4),
        })

    # Capture rich step-by-step decision trace on evaluation scenarios
    steps: list[dict[str, Any]] = []
    for idx, (tokens, target_id, _val, reason) in enumerate(eval_scenarios):
        steps.append(
            inspect_single_decision(
                model,
                tokens,
                step_idx=idx + 1,
                target_action=ACTIONS[target_id],
                oracle_reason=reason,
            )
        )

    final_metrics = training_curve[-1]
    eval_acc = round(sum(1 for s in steps if s["correct"]) / max(1, len(steps)), 4)
    avg_entropy = round(sum(s["entropy"] for s in steps) / max(1, len(steps)), 4)

    ckpt_name = f"brain_{session_id or seed}_{d_model}.pt"
    ckpt_path = BRAIN_CHECKPOINTS_DIR / ckpt_name
    torch.save(
        {
            "state_dict": model.state_dict(),
            "d_model": d_model,
            "n_heads": n_heads,
            "vocab": VOCAB,
            "actions": ACTIONS,
        },
        ckpt_path,
    )

    architecture = {
        "model_class": "TinyDecisionTransformer",
        "d_model": d_model,
        "n_heads": n_heads,
        "n_layers": 2,
        "vocab_size": len(VOCAB),
        "n_actions": len(ACTIONS),
        "params_count": params_count,
        "device": str(device),
        "actions": ACTIONS,
        "vocab": VOCAB,
    }

    trace = {
        "title": title,
        "architecture": architecture,
        "training_curve": training_curve,
        "eval_accuracy": eval_acc,
        "avg_entropy": avg_entropy,
        "steps": steps,
    }

    return {
        "title": title,
        "model_name": f"TinyDecisionTransformer-d{d_model}",
        "params_count": params_count,
        "epochs": epochs,
        "final_accuracy": eval_acc,
        "final_loss": final_metrics["loss"],
        "avg_entropy": avg_entropy,
        "device": str(device),
        "checkpoint_path": str(ckpt_path),
        "trace": trace,
    }


def probe_saved_brain(checkpoint_path: str, tokens: list[str]) -> dict[str, Any]:
    """Load a saved brain checkpoint and inspect its live thinking on custom tokens."""
    ckpt = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    d_model = int(ckpt.get("d_model", 32))
    n_heads = int(ckpt.get("n_heads", 4))
    model = TinyDecisionTransformer(vocab_size=len(VOCAB), d_model=d_model, n_heads=n_heads)
    model.load_state_dict(ckpt["state_dict"])

    clean_tokens = [t if t in TOKEN_TO_ID else "PAD" for t in tokens[:8]]
    if not clean_tokens:
        clean_tokens = ["OBS:GOAL_EAST", "OBS:HAZARD_NONE", "ENG:HIGH", "MEM:SCANNED", "TOOL:READY", "CTX:EARLY"]
    target_id, reason = _oracle_action(clean_tokens)
    return inspect_single_decision(
        model,
        clean_tokens,
        step_idx=0,
        target_action=ACTIONS[target_id],
        oracle_reason=reason,
    )
