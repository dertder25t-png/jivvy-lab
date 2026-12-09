from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ResourceModeReq(BaseModel):
    mode: str


class ExperimentCreateReq(BaseModel):
    title: str
    hypothesis: str = ""
    script_path: str = "experiments/baseline_benchmark.py"
    args: list[str] = Field(default_factory=list)
    spec: dict[str, Any] = Field(default_factory=dict)
    priority: int = 5
    use_egpu: bool = True
    compute_budget_s: int = 300
    max_runtime_s: int | None = None  # None = use compute_budget_s; 0 = no runtime cap
    stall_timeout_s: int | None = None  # None = global JIVVY_STALL_S; 0 = never kill for silence
    max_memory_gb: float | None = None  # None = no per-experiment memory cap (bounds 0.5..memory_max_gb)
    limits_reason: str = ""


class ExperimentLimitsReq(BaseModel):
    max_runtime_s: int | None = None
    stall_timeout_s: int | None = None
    max_memory_gb: float | None = None
    reason: str = ""


class ExperimentApproveReq(BaseModel):
    approved_by: str = "researcher"


class ExperimentNotesReq(BaseModel):
    negative_result_notes: str


class MemoryCreateReq(BaseModel):
    category: str  # paper|discovery|idea|failed_approach|hypothesis|next_step|environment (free-form)
    title: str
    summary: str
    tags: list[str] = Field(default_factory=list)
    status: str = "active"
    evidence: str = ""


class MemoryUpdateReq(BaseModel):
    status: str | None = None
    summary: str | None = None
    evidence: str | None = None


class ChatSendReq(BaseModel):
    content: str
    session_id: str = "default"
    request_plan: bool = False
    agent: str = "agy"
    builder_agent: str = "claude"
    permission_mode: str | None = None
    include_context: bool = True
    include_history: bool = True
    model: str | None = None
    builder_model: str | None = None
    workflow_preset: str | None = None
    attachments: list[dict[str, str]] | None = None
    conversation_id: str | None = None
    reset_conversation: bool = False


class ChatDelegateReq(BaseModel):
    builder_model: str | None = None
    planner_model: str | None = None
    audit_mode: str = "smart"  # smart | always | skip
    effort: str | None = None  # low | medium | high


class ChatCompactReq(BaseModel):
    session_id: str = "default"
    token_limit: int = 16000
    force: bool = True


class AgentConfigUpdateReq(BaseModel):
    enabled: bool | None = None
    permission_mode: str | None = None
    token_budget_daily: int | None = None
    model_name: str | None = None


class AgentInvokeReq(BaseModel):
    agent: str
    role: str
    prompt: str
    include_context: bool = True
    conversation_id: str | None = None
    model: str | None = None


class ChatSteerReq(BaseModel):
    message: str
    mode: str = "interrupt"  # interrupt | followup


class BrainSmokeTestReq(BaseModel):
    title: str = "TinyDecisionTransformer Smoke Test"
    epochs: int = 18
    d_model: int = 32
    seed: int = 42


class BrainProbeReq(BaseModel):
    tokens: list[str]


class GitAnnotateReq(BaseModel):
    commit_hash: str
    reason: str
    experiment_id: int | None = None
    perf_delta: dict[str, Any] = Field(default_factory=dict)


class CloudflareConfigReq(BaseModel):
    hostname: str = ""
    access_aud: str = ""
    enabled: bool = False


class WatcherCreateReq(BaseModel):
    name: str
    watch_type: str = "periodic"  # log_file | experiment | periodic
    target: str = ""
    trigger_pattern: str = ""
    agent: str | None = None
    session_id: str | None = None
    prompt: str
    interval_s: int = 60
    oneshot: bool = False


class WatcherUpdateReq(BaseModel):
    enabled: bool | None = None
    interval_s: int | None = None
    prompt: str | None = None
