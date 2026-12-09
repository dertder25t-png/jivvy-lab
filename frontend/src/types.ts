export interface TelemetrySnapshot {
  ram: {
    total_mb: number;
    used_mb: number;
    available_mb: number;
    percent: number;
  };
  cpu: {
    cores: number;
    load_1m: number;
    load_5m: number;
    percent_est: number;
  };
  temps: Record<string, number>;
  egpu: {
    present: boolean;
    bound: boolean;
    status: string;
    pci_addr: string | null;
    device_id: string | null;
    driver: string | null;
    gpu_busy_percent: number | null;
    vram_total_mb: number;
    vram_used_mb: number;
    vram_percent: number;
  };
  resource_mode: string;
  active_experiments: Array<{
    id: number;
    title: string;
    status: string;
    started_at: string | null;
    metrics_json: string;
  }>;
  recent_completed: Array<{
    id: number;
    title: string;
    status: string;
    metrics_json: string;
    finished_at: string | null;
  }>;
  unresolved_alerts?: Array<{
    id: number;
    severity: string;
    event_type: string;
    message: string;
    action_taken: string;
    created_at: string;
  }>;
}

export interface Experiment {
  id: number;
  title: string;
  hypothesis: string;
  script_path: string;
  args_json: string;
  spec_json: string;
  spec_hash: string;
  benchmark_hash: string;
  locked: number;
  approved_by: string;
  status: string;
  priority: number;
  use_egpu: number;
  compute_budget_s: number;
  max_runtime_s?: number | null;
  max_memory_gb?: number | null;
  stall_timeout_s?: number | null;
  effective_max_runtime_s?: number;
  effective_stall_timeout_s?: number;
  elapsed_s?: number | null;
  limits_note?: string;
  git_commit: string;
  pid: number | null;
  metrics_json: string;
  error_message: string;
  negative_result_notes: string;
  log_path: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface MemoryItem {
  id: number;
  category: string;
  title: string;
  summary: string;
  tags_json: string;
  status: string;
  evidence: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: number;
  session_id: string;
  sender: string;
  content: string;
  plan_json: string;
  plan_status: string;
  created_at: string;
}

export interface AgentConfig {
  agent: string;
  enabled: number;
  permission_mode: string;
  token_budget_daily: number;
  tokens_used_today: number;
  budget_reset_date: string;
  model_name: string;
  cli_path: string;
}

export interface AgentRun {
  id: number;
  agent: string;
  role: string;
  prompt_summary: string;
  status: string;
  tokens_in: number;
  tokens_out: number;
  duration_ms: number;
  output_summary: string;
  conversation_id: string;
  created_at: string;
}

export interface CliToolStatus {
  name: string;
  installed: boolean;
  path: string;
}

export interface GitCommit {
  hash: string;
  full_hash: string;
  author: string;
  date: string;
  subject: string;
  reason: string;
  experiment_id: number | null;
  perf_delta: Record<string, unknown>;
}

export interface WatchdogEvent {
  id: number;
  severity: string;
  event_type: string;
  message: string;
  action_taken: string;
  resolved: number;
  created_at: string;
}

export interface BrainLayerSummary {
  name: string;
  mean: number;
  std: number;
  l2_norm: number;
  sparsity: number;
  histogram: number[];
  top_neurons: number[];
}

export interface BrainDecisionStep {
  step: number;
  tokens: string[];
  chosen_action: string;
  target_action: string | null;
  correct: boolean | null;
  oracle_reason: string;
  value_estimate: number;
  entropy: number;
  logit_margin: number;
  action_probs: Record<string, number>;
  action_logits: Record<string, number>;
  token_saliency: Record<string, number>;
  attention: {
    layer_0: number[][][];
    layer_1: number[][][];
  };
  layers: BrainLayerSummary[];
  narrative: string;
}

export interface BrainTrainingPoint {
  epoch: number;
  loss: number;
  policy_loss: number;
  value_loss: number;
  accuracy: number;
  entropy: number;
  grad_norm: number;
}

export interface BrainTrace {
  title: string;
  architecture: {
    model_class: string;
    d_model: number;
    n_heads: number;
    n_layers: number;
    vocab_size: number;
    n_actions: number;
    params_count: number;
    device: string;
    actions: string[];
    vocab: string[];
  };
  training_curve: BrainTrainingPoint[];
  eval_accuracy: number;
  avg_entropy: number;
  steps: BrainDecisionStep[];
}

export interface BrainSessionSummary {
  id: number;
  title: string;
  model_name: string;
  params_count: number;
  epochs: number;
  final_accuracy: number;
  final_loss: number;
  avg_entropy: number;
  device: string;
  created_at: string;
}

export interface BrainSessionDetail extends BrainSessionSummary {
  trace: BrainTrace;
}

export interface LiveBrainEvent {
  kind: 'thought' | 'decision' | 'metric' | 'error';
  line?: number;
  label: string;
  text: string;
  data?: Record<string, unknown>;
}

export interface LiveBrainRun {
  id: number;
  title: string;
  status: string;
  hypothesis: string;
  model: string;
  mode: string;
  use_egpu: boolean;
  started_at: string | null;
  finished_at: string | null;
  elapsed_s: number | null;
  metrics: Record<string, unknown>;
  events: LiveBrainEvent[];
  raw_tail: string[];
  total_lines_scanned: number;
}

export interface LiveBrainRunsResponse {
  has_active: boolean;
  active: LiveBrainRun[];
  recent: LiveBrainRun[];
}
