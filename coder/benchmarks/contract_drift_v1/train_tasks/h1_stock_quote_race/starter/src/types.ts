export interface Quote {
  symbol: string;
  price: number;
}

export type QuoteErrorCode = "not_found" | "server" | "network";

export class QuoteError extends Error {
  readonly code: QuoteErrorCode;
  readonly symbol: string;

  constructor(code: QuoteErrorCode, symbol: string, message: string) {
    super(message);
    this.name = "QuoteError";
    this.code = code;
    this.symbol = symbol;
  }
}

export type QuoteState =
  | { status: "idle" }
  | { status: "loading"; symbol: string }
  | { status: "success"; symbol: string; quote: Quote }
  | { status: "error"; symbol: string; error: QuoteError };

export const idleQuote: QuoteState = { status: "idle" };
