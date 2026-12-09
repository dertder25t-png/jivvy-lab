export type RoomId = string & { readonly __brand: "RoomId" };

export function parseRoomId(raw: string): RoomId | null {
  return /^R\d{3}-[A-D]$/.test(raw) ? (raw as RoomId) : null;
}

export interface BookingRequest {
  roomId: RoomId;
  nights: number;
  guest: string;
}

export interface Availability {
  roomId: RoomId;
  available: boolean;
}

export interface BookingConfirmation {
  reference: string;
}
