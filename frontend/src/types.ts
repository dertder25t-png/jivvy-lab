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
