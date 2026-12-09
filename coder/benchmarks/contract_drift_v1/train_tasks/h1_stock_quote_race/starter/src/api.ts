import type { Quote } from "./types";

export async function fetchQuote(symbol: string): Promise<Quote> {
  const res = await fetch(`http://localhost/api/quotes/${encodeURIComponent(symbol)}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const quote: Quote = await res.json();
  return quote;
}
