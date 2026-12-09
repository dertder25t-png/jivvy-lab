import { useEffect, useReducer } from "react";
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

  useEffect(() => {
    let active = true;
    fetch("http://localhost/api/plan-changes")
      .then((res) => res.json())
      .then((changes: PlanChange[]) => {
        if (active) dispatch({ type: "loaded", changes });
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <section>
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
