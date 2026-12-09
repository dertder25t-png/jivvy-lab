export class RoomFullError extends Error {
  readonly waitlistPosition: number;

  constructor(waitlistPosition: number) {
    super("Room is full");
    this.name = "RoomFullError";
    this.waitlistPosition = waitlistPosition;
  }
}
