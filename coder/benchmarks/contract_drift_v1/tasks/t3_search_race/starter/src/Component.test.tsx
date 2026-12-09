import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { SearchBox } from "./Component";
import { server } from "./mocks/server";

function gate() {
  let release: () => void = () => {};
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

// Query "a" is held until released; every other query answers immediately.
function useSlowFirstQuery(slow: Promise<void>, served: string[]) {
  server.use(
    http.get("http://localhost/api/search", async ({ request }) => {
      const q = new URL(request.url).searchParams.get("q") ?? "";
      if (q === "a") await slow;
      served.push(q);
      return HttpResponse.json([{ id: q, title: `result for ${q}` }]);
    }),
  );
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

describe("SearchBox", () => {
  it("ignores a stale response that arrives after a newer one", async () => {
    const slow = gate();
    const served: string[] = [];
    useSlowFirstQuery(slow.promise, served);
    const user = userEvent.setup();
    render(<SearchBox />);
    await user.type(screen.getByLabelText("Search"), "ab");
    expect(await screen.findByText("result for ab")).toBeInTheDocument();
    slow.release();
    await act(async () => {
      while (!served.includes("a")) await new Promise((resolve) => setTimeout(resolve, 5));
    });
    await settle();
    expect(screen.getByText("result for ab")).toBeInTheDocument();
    expect(screen.queryByText("result for a")).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("does not surface an aborted request as an error", async () => {
    const slow = gate();
    useSlowFirstQuery(slow.promise, []);
    const user = userEvent.setup();
    render(<SearchBox />);
    await user.type(screen.getByLabelText("Search"), "ab");
    expect(await screen.findByText("result for ab")).toBeInTheDocument();
    slow.release();
    await settle();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("still reports genuine failures", async () => {
    server.use(http.get("http://localhost/api/search", () => new HttpResponse(null, { status: 500 })));
    const user = userEvent.setup();
    render(<SearchBox />);
    await user.type(screen.getByLabelText("Search"), "x");
    expect(await screen.findByRole("alert")).toHaveTextContent("Search failed");
  });

  it("clears results when the query is emptied", async () => {
    const user = userEvent.setup();
    render(<SearchBox />);
    await user.type(screen.getByLabelText("Search"), "k");
    expect(await screen.findByText("result for k")).toBeInTheDocument();
    await user.clear(screen.getByLabelText("Search"));
    expect(screen.queryByText("result for k")).not.toBeInTheDocument();
  });
});
