export type WorkflowPresetId =
  | 'chat'
  | 'research'
  | 'build'
  | 'experiment'
  | 'debate'
  | 'autonomous'
  | 'audit';

export type AgentChoice = 'agy' | 'claude' | 'gemini';
export type PermChoice = 'auto' | 'acceptEdits' | 'plan';

export interface ChatSessionInfo {
  session_id: string;
  message_count: number;
  last_at: string;
  preview?: string;
  last_sender?: string;
}

export interface ModelOption {
  id: string;
  label: string;
}

export interface LiveEvent {
  seq?: number;
  ts?: number;
  type: string;
  agent?: string;
  model?: string;
  name?: string;
  detail?: string;
  text?: string;
  status?: string;
  elapsed_s?: number;
  idle_s?: number;
  stalled?: boolean;
}

export interface AttachmentItem {
  id: string;
  name: string;
  content: string;
  size: number;
}

export interface MessageMeta {
  builder_agent?: string;
  planner_agent?: string;
  model?: string;
  builder_model?: string;
  duration_ms?: number;
  tokens_in?: number;
  tokens_out?: number;
  trace?: LiveEvent[];
  role?: string;
  workflow_preset?: string;
  attachments?: Array<{ name: string; size?: number }>;
  run_status?: string;
}

export interface ActiveChatJob {
  job_id: string;
  session_id: string;
  agent: string;
  model: string;
  role: string;
  status: string;
  elapsed_s: number;
  idle_s?: number;
  stalled?: boolean;
  last_action?: string;
  event_count?: number;
  conversation_id?: string;
  queued_count?: number;
}

export interface WorkflowPresetConfig {
  id: WorkflowPresetId;
  label: string;
  shortDesc: string;
  requestPlan: boolean;
  defaultAgent: AgentChoice;
  defaultBuilder: AgentChoice;
  defaultPerm: PermChoice;
}

export const WORKFLOW_PRESETS: WorkflowPresetConfig[] = [
  {
    id: 'chat',
    label: 'Chat',
    shortDesc: 'Direct conversation with tools enabled',
    requestPlan: false,
    defaultAgent: 'agy',
    defaultBuilder: 'claude',
    defaultPerm: 'auto',
  },
  {
    id: 'research',
    label: 'Research',
    shortDesc: 'Deep synthesis of lab state & code',
    requestPlan: false,
    defaultAgent: 'agy',
    defaultBuilder: 'claude',
    defaultPerm: 'auto',
  },
  {
    id: 'build',
    label: 'Build',
    shortDesc: 'Plan → approve → implement → audit',
    requestPlan: true,
    defaultAgent: 'agy',
    defaultBuilder: 'claude',
    defaultPerm: 'auto',
  },
  {
    id: 'experiment',
    label: 'Experiment',
    shortDesc: 'Design reproducible benchmark run',
    requestPlan: true,
    defaultAgent: 'agy',
    defaultBuilder: 'claude',
    defaultPerm: 'plan',
  },
  {
    id: 'debate',
    label: 'Debate',
    shortDesc: 'Critique, counter-arguments & handoff',
    requestPlan: true,
    defaultAgent: 'claude',
    defaultBuilder: 'agy',
    defaultPerm: 'plan',
  },
  {
    id: 'autonomous',
    label: 'Autonomous',
    shortDesc: 'Multi-step milestones with safety gates',
    requestPlan: true,
    defaultAgent: 'agy',
    defaultBuilder: 'claude',
    defaultPerm: 'acceptEdits',
  },
  {
    id: 'audit',
    label: 'Audit',
    shortDesc: 'Integrity & diff review',
    requestPlan: false,
    defaultAgent: 'claude',
    defaultBuilder: 'agy',
    defaultPerm: 'plan',
  },
];

export function parseMeta(planJson: string): MessageMeta {
  try {
    return JSON.parse(planJson || '{}') as MessageMeta;
  } catch {
    return {};
  }
}

export function estimateTokens(text: string): number {
  if (!text) return 0;
  return Math.ceil(text.length / 4);
}
