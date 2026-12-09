import { useEffect, useState } from "react";
import { entryCents, findSpecials, formatPrice, kindLabel } from "./menu";
import type { MenuEntry } from "./types";

export function MenuBoard() {
  const [entries, setEntries] = useState<MenuEntry[]>([]);

  useEffect(() => {
    let active = true;
    fetch("http://localhost/api/menu")
      .then((res) => res.json())
      .then((items: MenuEntry[]) => {
        if (active) setEntries(items);
      });
    return () => {
      active = false;
    };
  }, []);

  const combos = findSpecials(entries);

  return (
    <section>
      <ul aria-label="Menu">
        {entries.map((e) => (
          <li key={e.id}>{`${e.name} (${kindLabel(e)}) ${formatPrice(entryCents(e, entries))}`}</li>
        ))}
      </ul>
      <h2>Today's specials</h2>
      {combos.length === 0 ? (
        <p>No specials today</p>
      ) : (
        <ul aria-label="Specials">
          {combos.map((c) => (
            <li key={c.id}>{`${c.name}: ${formatPrice(entryCents(c, entries))}`}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
