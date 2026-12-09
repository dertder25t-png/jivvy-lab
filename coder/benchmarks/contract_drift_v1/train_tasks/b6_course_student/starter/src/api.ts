import type { CourseCode, CourseInfo, Enrollment, EnrollmentReceipt, Validated } from "./types";

export async function lookupCourse(code: CourseCode): Promise<Validated<CourseInfo>> {
  const res = await fetch(`http://localhost/api/courses/${code}`);
  if (res.status === 404) throw new Error(`Course ${code} not found`);
  if (!res.ok) throw new Error(`Lookup failed (${res.status})`);
  const info: CourseInfo = await res.json();
  return info;
}

export async function submitEnrollment(enrollment: Enrollment): Promise<Validated<EnrollmentReceipt>> {
  const res = await fetch("http://localhost/api/enrollments", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(enrollment),
  });
  if (!res.ok) throw new Error(`Enrollment failed (${res.status})`);
  const receipt: EnrollmentReceipt = await res.json();
  return receipt;
}
