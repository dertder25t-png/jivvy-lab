import type { CourseInfo, EnrollmentReceipt } from "./types";

/** Validate an untrusted lookup body, or return null. */
export function parseCourseInfo(raw: unknown): CourseInfo | null {
  return null;
}

/** Validate an untrusted enrollment receipt body, or return null. */
export function parseReceipt(raw: unknown): EnrollmentReceipt | null {
  return null;
}

/** Read the waitlist position out of an untrusted 409 body, or return null. */
export function parseWaitlistPosition(raw: unknown): number | null {
  return null;
}
