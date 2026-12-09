import type { Ticket } from "./types";

export async function fetchTickets(): Promise<Ticket[]> {
  const res = await fetch("http://localhost/api/tickets");
  return (await res.json()) as Ticket[];
}
