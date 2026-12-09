import { WaitlistError } from "./errors";
import { parseCourseInfo, parseReceipt, parseWaitlistPosition } from "./parse";
import type { CourseCode, CourseInfo, Enrollment, EnrollmentReceipt, Validated } from "./types";

export async function lookupCourse(code: CourseCode): Promise<Validated<CourseInfo>> {
  const res = await fetch(`http://localhost/api/courses/${code}`);
  if (res.status === 404) return { ok: false, error: `Course ${code} not found` };
  if (!res.ok) return { ok: false, error: `Lookup failed (${res.status})` };
  const info = parseCourseInfo(await res.json());
  if (info === null) return { ok: false, error: "Invalid course data" };
  return { ok: true, value: info };
}

export async function submitEnrollment(enrollment: Enrollment): Promise<Validated<EnrollmentReceipt>> {
  const res = await fetch("http://localhost/api/enrollments", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(enrollment),
  });
  if (res.status === 409) {
    const position = parseWaitlistPosition(await res.json().catch(() => null));
    if (position !== null) throw new WaitlistError(position);
  }
  if (!res.ok) return { ok: false, error: `Enrollment failed (${res.status})` };
  const receipt = parseReceipt(await res.json());
  if (receipt === null) return { ok: false, error: "Invalid enrollment data" };
  return { ok: true, value: receipt };
}
