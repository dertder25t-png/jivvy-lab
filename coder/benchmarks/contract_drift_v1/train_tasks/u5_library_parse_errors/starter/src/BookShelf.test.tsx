import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { BookShelf } from "./BookShelf";
import { CATALOG_URL, server } from "./mocks/server";

const json = (body: unknown) => http.get(CATALOG_URL, () => HttpResponse.json(body as never), { once: true });
const status = (code: number) => http.get(CATALOG_URL, () => new HttpResponse(null, { status: code }), { once: true });

describe("BookShelf", () => {
  it("lists books", async () => {
    render(<BookShelf />);
    expect(await screen.findByText("Dune (412 pages)")).toBeInTheDocument();
    expect(screen.getByText("Emma (380 pages)")).toBeInTheDocument();
  });

  it("an empty list shows 'The catalog is empty' without retry", async () => {
    server.use(json([]));
    render(<BookShelf />);
    expect(await screen.findByText(/the catalog is empty/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("a body that is not an array is 'Unreadable catalog' with retry, then recovers", async () => {
    server.use(json({ books: [] }));
    const user = userEvent.setup();
    render(<BookShelf />);
    expect(await screen.findByText(/unreadable catalog/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Dune (412 pages)")).toBeInTheDocument();
  });

  it("one malformed entry makes the whole catalog unreadable", async () => {
    server.use(json([{ isbn: "1", title: "Ok", pages: 10 }, { isbn: "2", title: "Bad", pages: "many" }]));
    render(<BookShelf />);
    expect(await screen.findByText(/unreadable catalog/i)).toBeInTheDocument();
    expect(screen.queryByText(/Ok/)).not.toBeInTheDocument();
  });

  it("null entries are unreadable too", async () => {
    server.use(json([null]));
    render(<BookShelf />);
    expect(await screen.findByText(/unreadable catalog/i)).toBeInTheDocument();
  });

  it("HTTP failure is 'Library offline' with retry, sequence offline -> unreadable -> ready", async () => {
    server.use(json({ nope: true }));
    server.use(status(502));
    const user = userEvent.setup();
    render(<BookShelf />);
    expect(await screen.findByText(/library offline/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText(/unreadable catalog/i)).toBeInTheDocument();
    expect(screen.queryByText(/library offline/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Emma (380 pages)")).toBeInTheDocument();
  });

  it("a 404 is also treated as an empty catalog", async () => {
    server.use(status(404));
    render(<BookShelf />);
    expect(await screen.findByText(/the catalog is empty/i)).toBeInTheDocument();
  });
});
