import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { RecipeForm } from "./RecipeForm";
import { RECIPES_URL, server } from "./mocks/server";

const fail = (status: number, body: unknown = {}) =>
  http.post(RECIPES_URL, () => HttpResponse.json(body as never, { status }), { once: true });

async function fillAndSave(title: string) {
  const user = userEvent.setup();
  render(<RecipeForm />);
  await user.type(screen.getByLabelText("Title"), title);
  await user.click(screen.getByRole("button", { name: "Save" }));
  return user;
}

describe("RecipeForm", () => {
  it("saves a recipe", async () => {
    await fillAndSave("Pancakes");
    expect(await screen.findByText("Saved Pancakes")).toBeInTheDocument();
  });

  it("422 lists the server's problems and keeps the input", async () => {
    server.use(fail(422, { errors: ["Title too short", "Title must be unique"] }));
    await fillAndSave("Ab");
    expect(await screen.findByText("Title too short")).toBeInTheDocument();
    expect(screen.getByText("Title must be unique")).toBeInTheDocument();
    expect(screen.getByLabelText("Title")).toHaveValue("Ab");
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("422 with a body that has no usable errors array still shows 'Invalid recipe'", async () => {
    server.use(fail(422, { errors: "nope" }));
    await fillAndSave("Ab");
    expect(await screen.findByText("Invalid recipe")).toBeInTheDocument();
  });

  it("403 says the recipe is private and offers no retry", async () => {
    server.use(fail(403));
    await fillAndSave("Secret sauce");
    expect(await screen.findByText(/this recipe is private/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("500 shows 'Server error' and Retry resubmits the same title", async () => {
    server.use(fail(500));
    const user = await fillAndSave("Soup");
    expect(await screen.findByText(/server error/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Saved Soup")).toBeInTheDocument();
    expect(screen.queryByText(/server error/i)).not.toBeInTheDocument();
  });

  it("422 then 500 then success across resubmissions", async () => {
    server.use(fail(500));
    server.use(fail(422, { errors: ["Needs an ingredient"] }));
    const user = await fillAndSave("Toast");
    expect(await screen.findByText("Needs an ingredient")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/server error/i)).toBeInTheDocument();
    expect(screen.queryByText("Needs an ingredient")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Saved Toast")).toBeInTheDocument();
  });
});
