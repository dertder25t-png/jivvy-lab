import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { ItemList } from "./ItemList";
import { ITEMS_URL, server } from "./mocks/server";

const rateLimited = (retryAfter?: string) =>
  http.get(
    ITEMS_URL,
    () =>
      HttpResponse.json(
        { message: "slow down" },
        { status: 429, headers: retryAfter === undefined ? {} : { "Retry-After": retryAfter } },
      ),
    { once: true },
  );

const serverError = () =>
  http.get(ITEMS_URL, () => HttpResponse.json({ message: "boom" }, { status: 500 }), { once: true });

describe("ItemList error handling", () => {
  it("renders items on success", async () => {
    render(<ItemList />);
    expect(await screen.findByText("Alpha")).toBeInTheDocument();
    expect(screen.getByText("Beta")).toBeInTheDocument();
  });

  it("shows rate limit message with Retry-After seconds, then recovers on Retry", async () => {
    server.use(rateLimited("7"));
    const user = userEvent.setup();
    render(<ItemList />);
    expect(await screen.findByText(/rate limited/i)).toBeInTheDocument();
    expect(screen.getByText(/7 seconds/)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Alpha")).toBeInTheDocument();
    expect(screen.queryByText(/rate limited/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("shows a generic error for 500 (not rate limited) and recovers on Retry", async () => {
    server.use(serverError());
    const user = userEvent.setup();
    render(<ItemList />);
    expect(await screen.findByText(/something went wrong/i)).toBeInTheDocument();
    expect(screen.queryByText(/rate limited/i)).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Beta")).toBeInTheDocument();
  });

  it("handles a sequence of 429 then 500 then success", async () => {
    server.use(serverError());
    server.use(rateLimited("3"));
    const user = userEvent.setup();
    render(<ItemList />);
    expect(await screen.findByText(/3 seconds/)).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /retry/i }));
    expect(await screen.findByText(/something went wrong/i)).toBeInTheDocument();
    expect(screen.queryByText(/rate limited/i)).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Alpha")).toBeInTheDocument();
  });

  it("copes with a 429 that has no Retry-After header", async () => {
    server.use(rateLimited());
    const user = userEvent.setup();
    render(<ItemList />);
    expect(await screen.findByText(/rate limited/i)).toBeInTheDocument();
    expect(screen.queryByText(/NaN|null|undefined/)).not.toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Alpha")).toBeInTheDocument();
  });
});
