import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MetricsPanel } from "./MetricsPanel";
import { server } from "./mocks/server";

afterEach(() => vi.restoreAllMocks());

function gate() {
  let release: () => void = () => {};
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
  });
}

const status = (code: number) => http.get("http://localhost/api/metrics/:panel", () => new HttpResponse(null, { status: code }));

describe("MetricsPanel", () => {
  it("shows the latest value and the number of points", async () => {
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByText("Latest cpu: 30")).toBeInTheDocument();
    expect(screen.getByText("3 points")).toBeInTheDocument();
  });

  it("shows an empty state", async () => {
    server.use(http.get("http://localhost/api/metrics/:panel", () => HttpResponse.json({ points: [] })));
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByText("No data yet")).toBeInTheDocument();
  });

  it("explains a 403 as missing access", async () => {
    server.use(status(403));
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access to this panel");
  });

  it("explains a 404 as a missing panel", async () => {
    server.use(status(404));
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Panel not found");
  });

  it("reports other statuses with the status code", async () => {
    server.use(status(500));
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Server error 500");
  });

  it("names the invalid field when the payload is malformed", async () => {
    server.use(http.get("http://localhost/api/metrics/:panel", () => HttpResponse.json({ points: [{ t: 1, value: "high" }] })));
    const first = render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Bad data in field value");
    first.unmount();
    server.use(http.get("http://localhost/api/metrics/:panel", () => HttpResponse.json({ points: "none" })));
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Bad data in field points");
  });

  it("treats a failed connection as an unexpected failure", async () => {
    server.use(http.get("http://localhost/api/metrics/:panel", () => HttpResponse.error()));
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Unexpected failure");
  });

  it("reloads after an error", async () => {
    let calls = 0;
    server.use(
      http.get("http://localhost/api/metrics/:panel", () => {
        calls += 1;
        if (calls === 1) return new HttpResponse(null, { status: 500 });
        return HttpResponse.json({ points: [{ t: 1, value: 7 }] });
      }),
    );
    const user = userEvent.setup();
    render(<MetricsPanel panel="cpu" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Server error 500");
    await user.click(screen.getByRole("button", { name: "Reload" }));
    expect(await screen.findByText("Latest cpu: 7")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("cancels the in-flight request on unmount", async () => {
    const slow = gate();
    let requested = false;
    server.use(
      http.get("http://localhost/api/metrics/:panel", async () => {
        requested = true;
        await slow.promise;
        return HttpResponse.json({ points: [{ t: 1, value: 1 }] });
      }),
    );
    const spy = vi.spyOn(globalThis, "fetch");
    const { unmount } = render(<MetricsPanel panel="cpu" />);
    await waitFor(() => expect(requested).toBe(true));
    const signal = spy.mock.calls[0]?.[1]?.signal;
    expect(signal).toBeDefined();
    expect(signal?.aborted).toBe(false);
    unmount();
    expect(signal?.aborted).toBe(true);
    slow.release();
    await settle();
  });

  it("ignores a late response for the previous panel", async () => {
    const slow = gate();
    server.use(
      http.get("http://localhost/api/metrics/:panel", async ({ params }) => {
        if (params.panel === "cpu") {
          await slow.promise;
          return HttpResponse.json({ points: [{ t: 1, value: 111 }] });
        }
        return HttpResponse.json({ points: [{ t: 1, value: 222 }] });
      }),
    );
    const { rerender } = render(<MetricsPanel panel="cpu" />);
    rerender(<MetricsPanel panel="mem" />);
    expect(await screen.findByText("Latest mem: 222")).toBeInTheDocument();
    slow.release();
    await settle();
    expect(screen.getByText("Latest mem: 222")).toBeInTheDocument();
    expect(screen.queryByText("Latest cpu: 111")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
