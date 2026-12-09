import { useState } from "react";
import { usePlaceSuggestions } from "./usePlaceSuggestions";

export function PlaceInput() {
  const [text, setText] = useState("");
  const state = usePlaceSuggestions(text);

  return (
    <div>
      <label>
        City
        <input value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      {state.status === "loading" && <p role="status">Looking up places</p>}
      {state.status === "success" && state.places.length === 0 && <p>No places match</p>}
      {state.status === "success" && state.places.length > 0 && (
        <ul>
          {state.places.map((p) => (
            <li key={p.id}>{`${p.name}, ${p.region}`}</li>
          ))}
        </ul>
      )}
      {state.status === "error" && (
        <p role="alert">{state.error.status === 429 ? "Too many lookups, slow down" : `Lookup failed (${state.error.status})`}</p>
      )}
    </div>
  );
}
