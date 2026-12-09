import { useState } from "react";
import type { FormEvent } from "react";
import { saveRecipe } from "./api";
import { PrivateRecipeError, RecipeValidationError } from "./types";
import type { SubmitState } from "./types";

export function RecipeForm() {
  const [title, setTitle] = useState("");
  const [state, setState] = useState<SubmitState>({ kind: "idle" });

  function send() {
    setState({ kind: "saving" });
    saveRecipe(title).then(
      (recipe) => setState({ kind: "saved", recipe }),
      (err: unknown) => {
        if (err instanceof RecipeValidationError) setState({ kind: "invalid", problems: err.problems });
        else if (err instanceof PrivateRecipeError) setState({ kind: "private" });
        else setState({ kind: "failed" });
      },
    );
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    send();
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
      {state.kind === "invalid" && (
        <div role="alert">
          {state.problems.length === 0 ? (
            <p>Invalid recipe</p>
          ) : (
            <ul>
              {state.problems.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {state.kind === "private" && <p role="alert">This recipe is private</p>}
      {state.kind === "failed" && (
        <div role="alert">
          <p>Server error</p>
          <button type="button" onClick={send}>
            Retry
          </button>
        </div>
      )}
    </form>
  );
}
