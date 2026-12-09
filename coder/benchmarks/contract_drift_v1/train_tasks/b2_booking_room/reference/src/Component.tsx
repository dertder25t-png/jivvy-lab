import { useState } from "react";
import type { FormEvent } from "react";
import { checkAvailability, createBooking } from "./api";
import { RoomFullError } from "./errors";
import { parseRoomId } from "./types";

export function BookingForm() {
  const [room, setRoom] = useState("");
  const [guest, setGuest] = useState("");
  const [nights, setNights] = useState("1");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setDone(null);
    const roomId = parseRoomId(room.trim());
    if (roomId === null) {
      setError("Invalid room id");
      return;
    }
    const guestName = guest.trim();
    if (guestName === "") {
      setError("Guest name is required");
      return;
    }
    try {
      const availability = await checkAvailability(roomId);
      if (!availability.available) {
        setError(`Room ${roomId} is not available`);
        return;
      }
      const confirmation = await createBooking({ roomId, nights: Number(nights), guest: guestName });
      setDone(`Booked ${roomId}: ${confirmation.reference}`);
    } catch (err: unknown) {
      if (err instanceof RoomFullError) {
        setError(`Room is full: waitlist position ${err.waitlistPosition}`);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("Something went wrong");
      }
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Room ID
        <input value={room} onChange={(e) => setRoom(e.target.value)} />
      </label>
      <label>
        Guest name
        <input value={guest} onChange={(e) => setGuest(e.target.value)} />
      </label>
      <label>
        Nights
        <select value={nights} onChange={(e) => setNights(e.target.value)}>
          <option value="1">1</option>
          <option value="2">2</option>
          <option value="3">3</option>
        </select>
      </label>
      <button type="submit">Book room</button>
      {done !== null && <p role="status">{done}</p>}
      {error !== null && <p role="alert">{error}</p>}
    </form>
  );
}
