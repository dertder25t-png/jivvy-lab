import { useState } from "react";
import type { FormEvent } from "react";
import { lookupCourse, submitEnrollment } from "./api";
import { WaitlistError } from "./errors";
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
      if (!studentId.ok) {
        setError(studentId.error);
        return;
      }
      const courseCode = validateCourseCode(course);
      if (!courseCode.ok) {
        setError(courseCode.error);
        return;
      }
      const info = await lookupCourse(courseCode.value);
      if (!info.ok) {
        setError(info.error);
        return;
      }
      if (info.value.seatsLeft === 0) {
        setError(`Course ${courseCode.value} is full`);
        return;
      }
      const receipt = await submitEnrollment({ studentId: studentId.value, courseCode: courseCode.value });
      if (!receipt.ok) {
        setError(receipt.error);
        return;
      }
      setDone(`Enrolled in ${info.value.title}: ${receipt.value.enrollmentId}`);
    } catch (err: unknown) {
      if (err instanceof WaitlistError) setError(`You are number ${err.position} on the waitlist`);
      else setError("Something went wrong");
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
