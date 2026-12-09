import { useState } from "react";
import { useQuote } from "./useQuote";

export function QuoteBoard() {
  const [symbol, setSymbol] = useState("");
  const state = useQuote(symbol);

  return (
    <div>
      <label>
        Symbol
        <input value={symbol} onChange={(e) => setSymbol(e.target.value)} />
      </label>
      {state.status === "loading" && <p role="status">{`Loading ${state.symbol}`}</p>}
      {state.status === "success" && <p>{`${state.quote.symbol}: ${state.quote.price.toFixed(2)}`}</p>}
      {state.status === "error" && (
        <p role="alert">
          {state.error.code === "not_found"
            ? `Unknown symbol ${state.error.symbol}`
            : state.error.code === "server"
              ? "Quote service error"
              : "Network problem"}
        </p>
      )}
    </div>
  );
}
