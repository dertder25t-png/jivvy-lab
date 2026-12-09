import type { Availability, BookingConfirmation, BookingRequest } from "./types";

interface LooseBooking {
  roomId: string;
  nights: number;
  guest: string;
}

export async function checkAvailability(roomId: string): Promise<Availability> {
  const res = await fetch(`http://localhost/api/rooms/${roomId}/availability`);
  if (!res.ok) throw new Error(`Availability check failed (${res.status})`);
  const availability: Availability = await res.json();
  return availability;
}

export async function createBooking(request: LooseBooking): Promise<BookingConfirmation> {
  const body: BookingRequest = request;
  const res = await fetch("http://localhost/api/bookings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Booking failed (${res.status})`);
  const confirmation: BookingConfirmation = await res.json();
  return confirmation;
}
