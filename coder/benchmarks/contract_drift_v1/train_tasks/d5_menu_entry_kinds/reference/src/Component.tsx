import { useEffect, useState } from "react";
import { entryCents, findCombos, formatPrice, kindLabel } from "./menu";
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

  const combos = findCombos(entries);

  return (
    <section>
      <ul aria-label="Menu">
        {entries.map((e) => (
          <li key={e.id}>{`${e.name} (${kindLabel(e)}) ${formatPrice(entryCents(e, entries))}`}</li>
        ))}
      </ul>
      <h2>Combos</h2>
      {combos.length === 0 ? (
        <p>No combos today</p>
      ) : (
        <ul aria-label="Combos">
          {combos.map((c) => (
            <li key={c.id}>{`${c.name}: ${formatPrice(entryCents(c, entries))}`}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
