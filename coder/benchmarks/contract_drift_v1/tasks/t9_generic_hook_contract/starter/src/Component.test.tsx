import { act, render, renderHook, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { ForecastPanel } from "./Component";
import { server } from "./mocks/server";
import { NotFoundError } from "./types";
import { useResource } from "./useResource";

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

describe("ForecastPanel", () => {
  it("loads the first city", async () => {
    render(<ForecastPanel />);
    expect(screen.getByRole("status")).toHaveTextContent("Loading forecast...");
    expect(await screen.findByText("Oslo: -2 C, snow")).toBeInTheDocument();
  });

  it("ignores a stale response that arrives after a city switch", async () => {
    const slow = gate();
    const served: string[] = [];
    server.use(
      http.get("http://localhost/api/forecast", async ({ request }) => {
        const city = new URL(request.url).searchParams.get("city") ?? "";
        if (city === "Oslo") await slow.promise;
        served.push(city);
        return HttpResponse.json({ city, tempC: city === "Oslo" ? -2 : 21, summary: city === "Oslo" ? "snow" : "fog" });
      }),
    );
    const user = userEvent.setup();
    render(<ForecastPanel />);
    await user.click(screen.getByRole("button", { name: "Lima" }));
    expect(await screen.findByText("Lima: 21 C, fog")).toBeInTheDocument();
    slow.release();
    await act(async () => {
      while (!served.includes("Oslo")) await new Promise((resolve) => setTimeout(resolve, 5));
    });
    await settle();
    expect(screen.getByText("Lima: 21 C, fog")).toBeInTheDocument();
    expect(screen.queryByText("Oslo: -2 C, snow")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("renders a typed message for an unknown city", async () => {
    const user = userEvent.setup();
    render(<ForecastPanel />);
    await user.click(screen.getByRole("button", { name: "Atlantis" }));
    expect(await screen.findByRole("alert")).toHaveTextContent('No forecast for "Atlantis"');
  });

  it("renders the status for server errors", async () => {
    server.use(http.get("http://localhost/api/forecast", () => HttpResponse.json({}, { status: 503 })));
    render(<ForecastPanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Server error (status 503)");
  });

  it("maps a dropped connection to a network message", async () => {
    server.use(http.get("http://localhost/api/forecast", () => HttpResponse.error()));
    render(<ForecastPanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Network unavailable, check your connection");
  });

  it("recovers from an error when another city is chosen", async () => {
    const user = userEvent.setup();
    render(<ForecastPanel />);
    await screen.findByText("Oslo: -2 C, snow");
    await user.click(screen.getByRole("button", { name: "Atlantis" }));
    await screen.findByRole("alert");
    await user.click(screen.getByRole("button", { name: "Lima" }));
    expect(await screen.findByText("Lima: 21 C, fog")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("useResource", () => {
  it("aborts the previous request on dependency change and on unmount", async () => {
    const signals: AbortSignal[] = [];
    const { result, rerender, unmount } = renderHook(
      ({ id }: { id: number }) =>
        useResource<number, Error>((signal) => {
          signals.push(signal);
          return Promise.resolve(id);
        }, [id]),
      { initialProps: { id: 1 } },
    );
    await act(async () => {});
    rerender({ id: 2 });
    await act(async () => {});
    expect(signals).toHaveLength(2);
    expect(signals[0].aborted).toBe(true);
    expect(signals[1].aborted).toBe(false);
    expect(result.current).toEqual({ status: "success", data: 2 });
    unmount();
    expect(signals[1].aborted).toBe(true);
  });

  it("never surfaces an aborted request as an error", async () => {
    const { result, rerender } = renderHook(
      ({ id }: { id: number }) =>
        useResource<number, Error>(
          (signal) =>
            new Promise<number>((resolve, reject) => {
              if (id === 2) return resolve(2);
              signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
            }),
          [id],
        ),
      { initialProps: { id: 1 } },
    );
    rerender({ id: 2 });
    await settle();
    expect(result.current).toEqual({ status: "success", data: 2 });
  });

  it("exposes the error with the caller's error type", async () => {
    const { result } = renderHook(() =>
      useResource<string, NotFoundError>(() => Promise.reject(new NotFoundError("Rome")), []),
    );
    await settle();
    const state = result.current;
    expect(state.status).toBe("error");
    if (state.status === "error") expect(state.error.city).toBe("Rome");
  });
});
