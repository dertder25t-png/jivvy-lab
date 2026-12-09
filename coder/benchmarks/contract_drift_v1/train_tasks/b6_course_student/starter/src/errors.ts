/** Thrown by submitEnrollment when the course is full and the student was put on a waitlist. */
export class WaitlistError extends Error {
  readonly position: number;

  constructor(position: number) {
    super(`Waitlisted at position ${position}`);
    this.name = "WaitlistError";
    this.position = position;
  }
}
