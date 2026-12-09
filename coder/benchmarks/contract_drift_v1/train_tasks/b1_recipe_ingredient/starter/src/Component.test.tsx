import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { RecipeLineForm } from "./Component";
import { server } from "./mocks/server";

interface Calls {
  posts: unknown[];
  lookups: string[];
}

function mockApi(): Calls {
  const calls: Calls = { posts: [], lookups: [] };
  server.use(
    http.post("http://localhost/api/recipes/:slug/lines", async ({ request, params }) => {
      calls.posts.push({ slug: params.slug, body: await request.json() });
      return HttpResponse.json({ slug: String(params.slug), lineCount: 2 });
    }),
    http.get("http://localhost/api/ingredients/:id", ({ params }) => {
      calls.lookups.push(String(params.id));
      return HttpResponse.json({ id: String(params.id), name: "Flour" });
    }),
  );
  return calls;
}

async function fill(id: string, grams: string) {
  const user = userEvent.setup();
  render(<RecipeLineForm slug="pancakes" />);
  await user.type(screen.getByLabelText("Ingredient ID"), id);
  if (grams !== "") await user.type(screen.getByLabelText("Grams"), grams);
  await user.click(screen.getByRole("button", { name: "Add to recipe" }));
}

describe("RecipeLineForm", () => {
  it("adds a validated line and shows the looked-up name", async () => {
    const calls = mockApi();
    await fill("  ing-042 ", "250");
    expect(await screen.findByText("Added Flour (250 g)")).toBeInTheDocument();
    expect(calls.posts).toEqual([{ slug: "pancakes", body: { ingredientId: "ing-042", grams: 250 } }]);
    expect(calls.lookups).toEqual(["ing-042"]);
  });

  it("rejects a malformed ingredient id without any request", async () => {
    const calls = mockApi();
    await fill("flour", "250");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid ingredient id");
    expect(calls.posts).toEqual([]);
    expect(calls.lookups).toEqual([]);
  });

  it.each(["0", "-5", "2.5", "abc", ""])("rejects grams %j without any request", async (grams) => {
    const calls = mockApi();
    await fill("ing-007", grams);
    expect(await screen.findByRole("alert")).toHaveTextContent("Grams must be a positive number");
    expect(calls.posts).toEqual([]);
    expect(calls.lookups).toEqual([]);
  });

  it("reports a failed add and skips the lookup", async () => {
    const calls = mockApi();
    server.use(http.post("http://localhost/api/recipes/:slug/lines", () => new HttpResponse(null, { status: 500 })));
    await fill("ing-007", "10");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not add line (500)");
    expect(calls.lookups).toEqual([]);
  });

  it("reports a failed lookup", async () => {
    mockApi();
    server.use(http.get("http://localhost/api/ingredients/:id", () => new HttpResponse(null, { status: 404 })));
    await fill("ing-007", "10");
    expect(await screen.findByRole("alert")).toHaveTextContent("Ingredient lookup failed (404)");
  });
});
