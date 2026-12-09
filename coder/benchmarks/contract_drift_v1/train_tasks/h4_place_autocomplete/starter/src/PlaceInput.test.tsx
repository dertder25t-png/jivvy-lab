import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PlaceInput } from "./PlaceInput";
import { server } from "./mocks/server";

function gate() {
  let release: () => void = () => {};
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

// The prefix "pa" is held until released; every other prefix answers immediately.
function holdPa(slow: Promise<void>, served: string[]) {
  server.use(
    http.get("http://localhost/api/places", async ({ request }) => {
      const prefix = new URL(request.url).searchParams.get("prefix") ?? "";
      if (prefix === "pa") await slow;
      served.push(prefix);
      return HttpResponse.json([{ id: `${prefix}-1`, name: `${prefix} City`, region: "North" }]);
    }),
  );
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

async function untilServed(served: string[], prefix: string) {
  await act(async () => {
    while (!served.includes(prefix)) await new Promise((resolve) => setTimeout(resolve, 5));
  });
}

describe("PlaceInput", () => {
  it("shows suggestions for the typed prefix", async () => {
    const user = userEvent.setup();
    render(<PlaceInput />);
    await user.type(screen.getByLabelText("City"), "lis");
    expect(await screen.findByText("lis City, North")).toBeInTheDocument();
  });

  it("does not look up prefixes shorter than the minimum", async () => {
    const served: string[] = [];
    holdPa(Promise.resolve(), served);
    const user = userEvent.setup();
    render(<PlaceInput />);
    await user.type(screen.getByLabelText("City"), "p");
    await settle();
    expect(served).toEqual([]);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });

  it("ignores a stale response that arrives after a newer one", async () => {
    const slow = gate();
    const served: string[] = [];
    holdPa(slow.promise, served);
    const user = userEvent.setup();
    render(<PlaceInput />);
    await user.type(screen.getByLabelText("City"), "par");
    expect(await screen.findByText("par City, North")).toBeInTheDocument();
    slow.release();
    await untilServed(served, "pa");
    await settle();
    expect(screen.getByText("par City, North")).toBeInTheDocument();
    expect(screen.queryByText("pa City, North")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows nothing when the input is cleared while a lookup is pending", async () => {
    const slow = gate();
    const served: string[] = [];
    holdPa(slow.promise, served);
    const user = userEvent.setup();
    render(<PlaceInput />);
    await user.type(screen.getByLabelText("City"), "pa");
    expect(await screen.findByRole("status")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("City"));
    slow.release();
    await untilServed(served, "pa");
    await settle();
    expect(screen.queryByText("pa City, North")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows an empty message when nothing matches", async () => {
    server.use(http.get("http://localhost/api/places", () => HttpResponse.json([])));
    const user = userEvent.setup();
    render(<PlaceInput />);
    await user.type(screen.getByLabelText("City"), "zz");
    expect(await screen.findByText("No places match")).toBeInTheDocument();
  });

  it("explains rate limiting", async () => {
    server.use(http.get("http://localhost/api/places", () => new HttpResponse(null, { status: 429 })));
    const user = userEvent.setup();
    render(<PlaceInput />);
    await user.type(screen.getByLabelText("City"), "zz");
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many lookups, slow down");
  });

  it("reports other failures with the status", async () => {
    server.use(http.get("http://localhost/api/places", () => new HttpResponse(null, { status: 500 })));
    const user = userEvent.setup();
    render(<PlaceInput />);
    await user.type(screen.getByLabelText("City"), "zz");
    expect(await screen.findByRole("alert")).toHaveTextContent("Lookup failed (500)");
  });
});
