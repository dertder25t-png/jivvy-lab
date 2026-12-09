export interface ErrorInfo {
  status: number | null;
  message: string;
}

/** Turn anything that can be caught (an unknown value) into a status and a message. */
export function describeError(err: unknown): ErrorInfo {
  if (typeof err === "string") return { status: null, message: err };
  if (typeof err === "object" && err !== null) {
    const status = "status" in err && typeof err.status === "number" ? err.status : null;
    if ("message" in err && typeof err.message === "string") return { status, message: err.message };
  }
  return { status: null, message: "Unknown error" };
}
