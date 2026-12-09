import { useState } from "react";
import { useJobProgress } from "./useJobProgress";

export function JobTracker({ intervalMs }: { intervalMs: number }) {
  const [jobId, setJobId] = useState("a");
  const [finished, setFinished] = useState<string[]>([]);
  const state = useJobProgress(jobId, intervalMs, (progress) => setFinished([...finished, progress.jobId]));

  return (
    <div>
      {["a", "b", "slow", "missing", "broken"].map((id) => (
        <button key={id} onClick={() => setJobId(id)}>{`Track ${id}`}</button>
      ))}
      {state.status === "loading" && <p role="status">{`Loading ${state.jobId}`}</p>}
      {state.status === "success" && (
        <p>{state.progress.phase === "done" ? `${state.jobId}: done` : `${state.jobId}: ${state.progress.percent}%`}</p>
      )}
      {state.status === "error" && (
        <p role="alert">{state.error.status === 404 ? "Job not found" : `Job error (${state.error.status})`}</p>
      )}
      {finished.length > 0 && <p>{`Finished: ${finished.join(", ")}`}</p>}
    </div>
  );
}
