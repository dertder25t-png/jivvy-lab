import { useState } from "react";
import type { FormEvent } from "react";
import { saveRecipe } from "./api";
import type { SubmitState } from "./types";

export function RecipeForm() {
  const [title, setTitle] = useState("");
  const [state, setState] = useState<SubmitState>({ kind: "idle" });

  function submit(e: FormEvent) {
    e.preventDefault();
    setState({ kind: "saving" });
    saveRecipe(title).then(
      (recipe) => setState({ kind: "saved", recipe }),
      () => setState({ kind: "failed" }),
    );
  }

  return (
    <form onSubmit={submit}>
      <label>
        Title
        <input value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <button type="submit" disabled={state.kind === "saving"}>
        Save
      </button>
      {state.kind === "saved" && <p>Saved {state.recipe.title}</p>}
      {state.kind === "failed" && <p role="alert">Failed</p>}
    </form>
  );
}
