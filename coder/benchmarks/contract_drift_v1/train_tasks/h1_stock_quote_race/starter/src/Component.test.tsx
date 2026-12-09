import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { QuoteBoard } from "./Component";
import { server } from "./mocks/server";

function gate() {
  let release: () => void = () => {};
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

// The symbol "a" is held until released; every other symbol answers immediately.
function holdFirstSymbol(slow: Promise<void>, served: string[]) {
  server.use(
    http.get("http://localhost/api/quotes/:symbol", async ({ params }) => {
      const symbol = String(params.symbol);
      if (symbol === "a") await slow;
      served.push(symbol);
      return HttpResponse.json({ symbol, price: 100 + symbol.length });
    }),
  );
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

describe("QuoteBoard", () => {
  it("ignores a late response for a superseded symbol", async () => {
    const slow = gate();
    const served: string[] = [];
    holdFirstSymbol(slow.promise, served);
    const user = userEvent.setup();
    render(<QuoteBoard />);
    await user.type(screen.getByLabelText("Symbol"), "ab");
    expect(await screen.findByText("ab: 102.00")).toBeInTheDocument();
    slow.release();
    await act(async () => {
      while (!served.includes("a")) await new Promise((resolve) => setTimeout(resolve, 5));
    });
    await settle();
    expect(screen.getByText("ab: 102.00")).toBeInTheDocument();
    expect(screen.queryByText("a: 101.00")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("does not report a cancelled request as an error", async () => {
    const slow = gate();
    holdFirstSymbol(slow.promise, []);
    const user = userEvent.setup();
    render(<QuoteBoard />);
    await user.type(screen.getByLabelText("Symbol"), "ab");
    expect(await screen.findByText("ab: 102.00")).toBeInTheDocument();
    slow.release();
    await settle();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("returns to idle when the symbol is cleared while a request is pending", async () => {
    const slow = gate();
    const served: string[] = [];
    holdFirstSymbol(slow.promise, served);
    const user = userEvent.setup();
    render(<QuoteBoard />);
    await user.type(screen.getByLabelText("Symbol"), "a");
    expect(await screen.findByRole("status")).toHaveTextContent("Loading a");
    await user.clear(screen.getByLabelText("Symbol"));
    slow.release();
    await act(async () => {
      while (!served.includes("a")) await new Promise((resolve) => setTimeout(resolve, 5));
    });
    await settle();
    expect(screen.queryByText("a: 101.00")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("maps 404 to an unknown-symbol message", async () => {
    server.use(http.get("http://localhost/api/quotes/:symbol", () => new HttpResponse(null, { status: 404 })));
    const user = userEvent.setup();
    render(<QuoteBoard />);
    await user.type(screen.getByLabelText("Symbol"), "zz");
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown symbol zz");
  });

  it("maps other HTTP failures to a service error", async () => {
    server.use(http.get("http://localhost/api/quotes/:symbol", () => new HttpResponse(null, { status: 503 })));
    const user = userEvent.setup();
    render(<QuoteBoard />);
    await user.type(screen.getByLabelText("Symbol"), "q");
    expect(await screen.findByRole("alert")).toHaveTextContent("Quote service error");
  });

  it("maps a failed connection to a network problem", async () => {
    server.use(http.get("http://localhost/api/quotes/:symbol", () => HttpResponse.error()));
    const user = userEvent.setup();
    render(<QuoteBoard />);
    await user.type(screen.getByLabelText("Symbol"), "q");
    expect(await screen.findByRole("alert")).toHaveTextContent("Network problem");
  });
});
