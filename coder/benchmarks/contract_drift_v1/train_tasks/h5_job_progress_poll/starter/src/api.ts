import type { JobProgress } from "./types";

export async function fetchJobProgress(jobId: string): Promise<JobProgress> {
  const res = await fetch(`http://localhost/api/jobs/${encodeURIComponent(jobId)}/progress`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const progress: JobProgress = await res.json();
  return progress;
}
