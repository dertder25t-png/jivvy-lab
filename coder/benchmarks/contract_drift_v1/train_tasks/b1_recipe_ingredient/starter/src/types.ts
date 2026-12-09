export type IngredientId = string & { readonly __brand: "IngredientId" };

export function parseIngredientId(raw: string): IngredientId | null {
  return /^ing-\d{3,}$/.test(raw) ? (raw as IngredientId) : null;
}

export interface RecipeLine {
  ingredientId: IngredientId;
  grams: number;
}

export interface IngredientInfo {
  id: IngredientId;
  name: string;
}

export interface RecipeSummary {
  slug: string;
  lineCount: number;
}
