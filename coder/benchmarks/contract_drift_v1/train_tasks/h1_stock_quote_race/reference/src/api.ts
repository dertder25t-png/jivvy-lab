import { QuoteError } from "./types";
import type { Quote } from "./types";

export async function fetchQuote(symbol: string, signal?: AbortSignal): Promise<Quote> {
  let res: Response;
  try {
    res = await fetch(`http://localhost/api/quotes/${encodeURIComponent(symbol)}`, { signal });
  } catch (e: unknown) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new QuoteError("network", symbol, "Network error");
  }
  if (res.status === 404) throw new QuoteError("not_found", symbol, `Unknown symbol ${symbol}`);
  if (!res.ok) throw new QuoteError("server", symbol, `HTTP ${res.status}`);
  const quote: Quote = await res.json();
  return quote;
}
