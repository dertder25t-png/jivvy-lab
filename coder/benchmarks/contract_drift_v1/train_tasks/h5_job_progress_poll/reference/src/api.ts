import { JobError } from "./types";
import type { JobProgress } from "./types";

export async function fetchJobProgress(jobId: string, signal?: AbortSignal): Promise<JobProgress> {
  const res = await fetch(`http://localhost/api/jobs/${encodeURIComponent(jobId)}/progress`, { signal });
  if (!res.ok) throw new JobError(res.status, `HTTP ${res.status}`);
  const progress: JobProgress = await res.json();
  return progress;
}
