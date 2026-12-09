import { useEffect, useState } from "react";
import { fetchJobProgress } from "./api";
import { idleJob, JobError } from "./types";
import type { JobProgress, JobState } from "./types";

/** Polls a job every `intervalMs` until it is done (or fails), then calls `onDone` once. */
export function useJobProgress(jobId: string, intervalMs: number, onDone: (progress: JobProgress) => void): JobState {
  const [state, setState] = useState<JobState>(idleJob);

  useEffect(() => {
    setState({ status: "loading", jobId });
    const tick = () => {
      fetchJobProgress(jobId)
        .then((progress) => {
          setState({ status: "success", jobId, progress });
          if (progress.phase === "done") onDone(progress);
        })
        .catch(() => setState({ status: "error", jobId, error: new JobError(0, "Job failed") }));
    };
    tick();
    setInterval(tick, intervalMs);
  }, []);

  return state;
}
