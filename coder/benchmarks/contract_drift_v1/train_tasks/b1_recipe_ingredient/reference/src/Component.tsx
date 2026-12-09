import { useState } from "react";
import type { FormEvent } from "react";
import { addLine, fetchIngredient } from "./api";
import { parseIngredientId } from "./types";

export function RecipeLineForm({ slug }: { slug: string }) {
  const [ingredient, setIngredient] = useState("");
  const [grams, setGrams] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setDone(null);
    const id = parseIngredientId(ingredient.trim());
    if (id === null) {
      setError("Invalid ingredient id");
      return;
    }
    const amount = Number(grams.trim());
    if (!Number.isInteger(amount) || amount <= 0) {
      setError("Grams must be a positive number");
      return;
    }
    try {
      await addLine(slug, { ingredientId: id, grams: amount });
      const info = await fetchIngredient(id);
      setDone(`Added ${info.name} (${amount} g)`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Ingredient ID
        <input value={ingredient} onChange={(e) => setIngredient(e.target.value)} />
      </label>
      <label>
        Grams
        <input value={grams} onChange={(e) => setGrams(e.target.value)} />
      </label>
      <button type="submit">Add to recipe</button>
      {done !== null && <p role="status">{done}</p>}
      {error !== null && <p role="alert">{error}</p>}
    </form>
  );
}
