export type Validated<T> = { ok: true; value: T } | { ok: false; error: string };

export type StudentId = string & { readonly __brand: "StudentId" };
export type CourseCode = string & { readonly __brand: "CourseCode" };

export function validateStudentId(raw: string): Validated<StudentId> {
  const trimmed = raw.trim();
  if (/^S\d{7}$/.test(trimmed)) return { ok: true, value: trimmed as StudentId };
  return { ok: false, error: "Student id must look like S1234567" };
}

export function validateCourseCode(raw: string): Validated<CourseCode> {
  const trimmed = raw.trim().toUpperCase();
  if (/^[A-Z]{2,4}-\d{3}$/.test(trimmed)) return { ok: true, value: trimmed as CourseCode };
  return { ok: false, error: "Course code must look like CS-101" };
}

export interface Enrollment {
  studentId: StudentId;
  courseCode: CourseCode;
}

export interface CourseInfo {
  code: CourseCode;
  title: string;
  seatsLeft: number;
}

export interface EnrollmentReceipt {
  enrollmentId: string;
}
