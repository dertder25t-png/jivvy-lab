import { useEffect, useRef, useState } from "react";
import { fetchJobProgress } from "./api";
import { idleJob, JobError } from "./types";
import type { JobProgress, JobState } from "./types";

/** Polls a job every `intervalMs` until it is done (or fails), then calls `onDone` once. */
export function useJobProgress(jobId: string, intervalMs: number, onDone: (progress: JobProgress) => void): JobState {
  const [state, setState] = useState<JobState>(idleJob);
  const onDoneRef = useRef(onDone);
  useEffect(() => {
    onDoneRef.current = onDone;
  });

  useEffect(() => {
    const controller = new AbortController();
    let finished = false;
    let timer: ReturnType<typeof setInterval> | undefined;
    const stop = () => {
      finished = true;
      if (timer !== undefined) clearInterval(timer);
    };
    setState({ status: "loading", jobId });
    const tick = () => {
      fetchJobProgress(jobId, controller.signal)
        .then((progress) => {
          if (finished || controller.signal.aborted) return;
          setState({ status: "success", jobId, progress });
          if (progress.phase === "done") {
            stop();
            onDoneRef.current(progress);
          }
        })
        .catch((e: unknown) => {
          if (finished || controller.signal.aborted) return;
          stop();
          const error = e instanceof JobError ? e : new JobError(0, "Job failed");
          setState({ status: "error", jobId, error });
        });
    };
    tick();
    timer = setInterval(tick, intervalMs);
    return () => {
      stop();
      controller.abort();
    };
  }, [jobId, intervalMs]);

  return state;
}
