import { RoomFullError } from "./errors";
import type { Availability, BookingConfirmation, BookingRequest, RoomId } from "./types";

export async function checkAvailability(roomId: RoomId): Promise<Availability> {
  const res = await fetch(`http://localhost/api/rooms/${roomId}/availability`);
  if (!res.ok) throw new Error(`Availability check failed (${res.status})`);
  const body: unknown = await res.json();
  if (typeof body !== "object" || body === null || !("available" in body) || typeof body.available !== "boolean") {
    throw new Error("Malformed availability response");
  }
  return { roomId, available: body.available };
}

async function readBody(res: Response): Promise<unknown> {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

export async function createBooking(request: BookingRequest): Promise<BookingConfirmation> {
  const res = await fetch("http://localhost/api/bookings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  const body = await readBody(res);
  if (!res.ok) {
    if (
      res.status === 409 &&
      typeof body === "object" &&
      body !== null &&
      "code" in body &&
      body.code === "room_full" &&
      "waitlist" in body &&
      typeof body.waitlist === "number"
    ) {
      throw new RoomFullError(body.waitlist);
    }
    throw new Error(`Booking failed (${res.status})`);
  }
  if (typeof body !== "object" || body === null || !("reference" in body) || typeof body.reference !== "string") {
    throw new Error("Malformed booking response");
  }
  return { reference: body.reference };
}
