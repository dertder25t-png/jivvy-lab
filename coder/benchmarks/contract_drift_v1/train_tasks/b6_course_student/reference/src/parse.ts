import { validateCourseCode } from "./types";
import type { CourseInfo, EnrollmentReceipt } from "./types";

function isRecord(raw: unknown): raw is Record<string, unknown> {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw);
}

/** Validate an untrusted lookup body, or return null. */
export function parseCourseInfo(raw: unknown): CourseInfo | null {
  if (!isRecord(raw)) return null;
  const { code, title, seatsLeft } = raw;
  if (typeof code !== "string" || typeof title !== "string") return null;
  if (typeof seatsLeft !== "number" || !Number.isInteger(seatsLeft) || seatsLeft < 0) return null;
  const validated = validateCourseCode(code);
  if (!validated.ok) return null;
  return { code: validated.value, title, seatsLeft };
}

/** Validate an untrusted enrollment receipt body, or return null. */
export function parseReceipt(raw: unknown): EnrollmentReceipt | null {
  if (!isRecord(raw)) return null;
  const { enrollmentId } = raw;
  if (typeof enrollmentId !== "string" || enrollmentId === "") return null;
  return { enrollmentId };
}

/** Read the waitlist position out of an untrusted 409 body, or return null. */
export function parseWaitlistPosition(raw: unknown): number | null {
  if (!isRecord(raw)) return null;
  const { position } = raw;
  return typeof position === "number" && Number.isInteger(position) && position >= 1 ? position : null;
}
