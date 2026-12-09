import { DEFAULT_PLAN } from "./types";
import type { Action, PlanChange, State } from "./types";

export function applyChange(state: State, change: PlanChange): State {
  switch (change.kind) {
    case "upgrade":
      return { ...state, plan: change.to, status: "active", resumeOn: null };
    case "downgrade":
      return { ...state, plan: change.to, status: "active", resumeOn: null };
    case "cancel":
      return { ...state, status: "cancelled", resumeOn: null };
    case "pause":
      return { ...state, status: "paused", resumeOn: change.resumeOn };
    default: {
      const unhandled: never = change;
      return unhandled;
    }
  }
}

export function reducer(state: State, action: Action): State {
  switch (action.type) {
    case "loaded":
      return action.changes.reduce(applyChange, { ...state, changes: action.changes, plan: DEFAULT_PLAN, status: "active", resumeOn: null });
  }
}
