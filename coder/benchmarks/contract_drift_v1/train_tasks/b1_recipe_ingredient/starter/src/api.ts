import type { IngredientInfo, RecipeLine, RecipeSummary } from "./types";

interface LegacyLine {
  ingredientId: string;
  grams: number;
}

export async function addLine(slug: string, line: LegacyLine): Promise<RecipeSummary> {
  const body: RecipeLine = line;
  const res = await fetch(`http://localhost/api/recipes/${slug}/lines`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Could not add line (${res.status})`);
  const summary: RecipeSummary = await res.json();
  return summary;
}

export async function fetchIngredient(id: string): Promise<IngredientInfo> {
  const res = await fetch(`http://localhost/api/ingredients/${id}`);
  if (!res.ok) throw new Error(`Ingredient lookup failed (${res.status})`);
  const info: IngredientInfo = await res.json();
  return info;
}
