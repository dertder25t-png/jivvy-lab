import { useMetrics } from "./useMetrics";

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
      {state.status === "error" && <p role="alert">{state.error.message}</p>}
    </section>
  );
}
