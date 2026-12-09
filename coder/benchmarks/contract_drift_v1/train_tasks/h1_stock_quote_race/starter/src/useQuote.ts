import { useEffect, useState } from "react";
import { fetchQuote } from "./api";
import { idleQuote, QuoteError } from "./types";
import type { QuoteState } from "./types";

export function useQuote(symbol: string): QuoteState {
  const [state, setState] = useState<QuoteState>(idleQuote);

  useEffect(() => {
    const trimmed = symbol.trim();
    if (trimmed === "") {
      setState(idleQuote);
      return;
    }
    setState({ status: "loading", symbol: trimmed });
    fetchQuote(trimmed)
      .then((quote) => {
        setState({ status: "success", symbol: trimmed, quote });
      })
      .catch((e: unknown) => {
        const error = e instanceof QuoteError ? e : new QuoteError("network", trimmed, "Unexpected failure");
        setState({ status: "error", symbol: trimmed, error });
      });
  }, [symbol]);

  return state;
}
