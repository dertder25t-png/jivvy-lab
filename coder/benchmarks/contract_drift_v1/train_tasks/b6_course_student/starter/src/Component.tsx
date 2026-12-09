import { useState } from "react";
import type { FormEvent } from "react";
import { lookupCourse, submitEnrollment } from "./api";
import { validateCourseCode, validateStudentId } from "./types";

export function EnrollForm() {
  const [student, setStudent] = useState("");
  const [course, setCourse] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setDone(null);
    try {
      const studentId = validateStudentId(student);
      if (studentId === null) {
        setError("Student id must look like S1234567");
        return;
      }
      const courseCode = validateCourseCode(course);
      if (courseCode === null) {
        setError("Course code must look like CS-101");
        return;
      }
      const info = await lookupCourse(courseCode);
      if (info.seatsLeft === 0) {
        setError(`Course ${courseCode} is full`);
        return;
      }
      const receipt = await submitEnrollment({ studentId, courseCode });
      setDone(`Enrolled in ${info.title}: ${receipt.enrollmentId}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Student ID
        <input value={student} onChange={(e) => setStudent(e.target.value)} />
      </label>
      <label>
        Course code
        <input value={course} onChange={(e) => setCourse(e.target.value)} />
      </label>
      <button type="submit">Enroll</button>
      {done !== null && <p role="status">{done}</p>}
      {error !== null && <p role="alert">{error}</p>}
    </form>
  );
}
