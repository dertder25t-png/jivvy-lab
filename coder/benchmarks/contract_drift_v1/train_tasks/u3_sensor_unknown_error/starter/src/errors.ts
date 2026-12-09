export interface ErrorInfo {
  status: number | null;
  message: string;
}

/** Turn anything that can be caught (an unknown value) into a status and a message. */
export function describeError(err: unknown): ErrorInfo {
  return { status: null, message: "Unknown error" };
}
