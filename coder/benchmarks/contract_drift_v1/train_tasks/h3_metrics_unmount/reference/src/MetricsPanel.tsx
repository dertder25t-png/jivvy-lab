import { useMetrics } from "./useMetrics";
import { MetricsHttpError, MetricsParseError } from "./types";

function describeError(error: Error): string {
  if (error instanceof MetricsHttpError) {
    if (error.status === 403) return "You do not have access to this panel";
    if (error.status === 404) return "Panel not found";
    return `Server error ${error.status}`;
  }
  if (error instanceof MetricsParseError) return `Bad data in field ${error.field}`;
  return "Unexpected failure";
}

export function MetricsPanel({ panel }: { panel: string }) {
  const { state, reload } = useMetrics(panel);

  return (
    <section>
      <button onClick={reload}>Reload</button>
      {state.status === "loading" && <p role="status">{`Loading ${state.panel}`}</p>}
      {state.status === "success" && state.points.length === 0 && <p>No data yet</p>}
      {state.status === "success" && state.points.length > 0 && (
        <div>
          <p>{`Latest ${state.panel}: ${state.points[state.points.length - 1].value}`}</p>
          <p>{`${state.points.length} points`}</p>
        </div>
      )}
      {state.status === "error" && <p role="alert">{describeError(state.error)}</p>}
    </section>
  );
}
