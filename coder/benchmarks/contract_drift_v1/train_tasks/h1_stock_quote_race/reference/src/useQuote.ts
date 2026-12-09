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
    const controller = new AbortController();
    setState({ status: "loading", symbol: trimmed });
    fetchQuote(trimmed, controller.signal)
      .then((quote) => {
        if (controller.signal.aborted) return;
        setState({ status: "success", symbol: trimmed, quote });
      })
      .catch((e: unknown) => {
        if (controller.signal.aborted) return;
        const error = e instanceof QuoteError ? e : new QuoteError("network", trimmed, "Unexpected failure");
        setState({ status: "error", symbol: trimmed, error });
      });
    return () => controller.abort();
  }, [symbol]);

  return state;
}
