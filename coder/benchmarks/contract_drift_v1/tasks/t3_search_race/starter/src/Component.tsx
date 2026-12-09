import { useState } from "react";
import { useSearch } from "./useSearch";

export function SearchBox() {
  const [query, setQuery] = useState("");
  const { results, loading, error } = useSearch(query);

  return (
    <div>
      <label>
        Search
        <input value={query} onChange={(e) => setQuery(e.target.value)} />
      </label>
      {loading && <p role="status">Loading</p>}
      {error !== null && <p role="alert">{error}</p>}
      <ul>
        {results.map((r) => (
          <li key={r.id}>{r.title}</li>
        ))}
      </ul>
    </div>
  );
}
