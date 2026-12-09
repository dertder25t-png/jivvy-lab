import type { Availability, BookingConfirmation, BookingRequest, RoomId } from "./types";

export async function checkAvailability(roomId: RoomId): Promise<Availability> {
  const res = await fetch(`http://localhost/api/rooms/${roomId}/availability`);
  if (!res.ok) throw new Error(`Availability check failed (${res.status})`);
  const availability: Availability = await res.json();
  return availability;
}

export async function createBooking(request: BookingRequest): Promise<BookingConfirmation> {
  const res = await fetch("http://localhost/api/bookings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  if (!res.ok) throw new Error(`Booking failed (${res.status})`);
  const confirmation: BookingConfirmation = await res.json();
  return confirmation;
}
