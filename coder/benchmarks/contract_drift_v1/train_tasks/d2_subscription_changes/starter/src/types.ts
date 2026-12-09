export type PlanChange =
  | { kind: "upgrade"; id: string; from: string; to: string }
  | { kind: "downgrade"; id: string; from: string; to: string; effectiveOn: string }
  | { kind: "cancel"; id: string; reason: string }
  | { kind: "pause"; id: string; resumeOn: string };

export type Status = "active" | "cancelled" | "paused";

export interface State {
  changes: PlanChange[];
  plan: string;
  status: Status;
  resumeOn: string | null;
}

export type Action = { type: "loaded"; changes: PlanChange[] };

export const DEFAULT_PLAN = "free";

export const initialState: State = { changes: [], plan: DEFAULT_PLAN, status: "active", resumeOn: null };
