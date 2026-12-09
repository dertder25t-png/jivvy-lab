export interface JobProgress {
  jobId: string;
  percent: number;
  phase: "running" | "done";
}

export class JobError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "JobError";
    this.status = status;
  }
}

export type JobState =
  | { status: "idle" }
  | { status: "loading"; jobId: string }
  | { status: "success"; jobId: string; progress: JobProgress }
  | { status: "error"; jobId: string; error: JobError };

export const idleJob: JobState = { status: "idle" };
