import { useEffect, useReducer, useState } from "react";
import { PlanConflictError } from "./errors";
import { parsePlanChanges, readCurrentPlan } from "./parse";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { PlanChange } from "./types";

function describe(c: PlanChange): string {
  switch (c.kind) {
    case "upgrade":
      return `Upgraded ${c.from} -> ${c.to}`;
    case "downgrade":
      return `Downgraded ${c.from} -> ${c.to} on ${c.effectiveOn}`;
    case "cancel":
      return `Cancelled: ${c.reason}`;
    case "pause":
      return `Paused until ${c.resumeOn}`;
    default: {
      const unhandled: never = c;
      return unhandled;
    }
  }
}

export function PlanHistory() {
  const [state, dispatch] = useReducer(reducer, initialState);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const res = await fetch("http://localhost/api/plan-changes");
        if (res.status === 409) {
          const body: unknown = await res.json();
          throw new PlanConflictError(readCurrentPlan(body));
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const body: unknown = await res.json();
        if (active) dispatch({ type: "loaded", changes: parsePlanChanges(body) });
      } catch (err: unknown) {
        if (!active) return;
        if (err instanceof PlanConflictError) setError(`Plan conflict: current plan is ${err.currentPlan}`);
        else setError("Could not load plan history");
      }
    }
    void load();
    return () => {
      active = false;
    };
  }, []);

  return (
    <section>
      {error !== null && <p role="alert">{error}</p>}
      <p>
        Plan: {state.plan} ({state.status})
      </p>
      {state.resumeOn !== null && <p>Resumes on {state.resumeOn}</p>}
      <ul>
        {state.changes.map((c) => (
          <li key={c.id}>{describe(c)}</li>
        ))}
      </ul>
    </section>
  );
}
