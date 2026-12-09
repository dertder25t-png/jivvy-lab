import { ApiError, AuthError, RateLimitError, ServerError } from "./types";
import type { Ticket } from "./types";

const DEFAULT_RETRY_SECONDS = 30;

function parseRetryAfter(raw: string | null): number {
  if (raw === null) return DEFAULT_RETRY_SECONDS;
  const n = Number(raw);
  return Number.isFinite(n) && n >= 0 ? n : DEFAULT_RETRY_SECONDS;
}

export async function fetchTickets(): Promise<Ticket[]> {
  const res = await fetch("http://localhost/api/tickets");
  if (res.status === 401) throw new AuthError();
  if (res.status === 429) throw new RateLimitError(parseRetryAfter(res.headers.get("Retry-After")));
  if (res.status === 500) throw new ServerError();
  if (!res.ok) throw new ApiError(res.status);
  return res.json();
}
