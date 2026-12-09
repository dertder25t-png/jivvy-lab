import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { JobTracker } from "./JobTracker";
import { requestCounts, resetCounts, server } from "./mocks/server";

/** Let real time pass (inside act) so intervals and responses can fire. */
const settle = (ms: number) =>
  act(async () => {
    await new Promise<void>((r) => setTimeout(r, ms));
  });

beforeEach(() => resetCounts());

describe("JobTracker", () => {
  it("polls until the job is done and reports it", async () => {
    render(<JobTracker intervalMs={30} />);
    expect(await screen.findByText("a: done")).toBeInTheDocument();
    expect(screen.getByText("Finished: a")).toBeInTheDocument();
  });

  it("stops polling once the job is done", async () => {
    render(<JobTracker intervalMs={30} />);
    await screen.findByText("a: done");
    const after = requestCounts.a;
    expect(after).toBe(3);
    await settle(150);
    expect(requestCounts.a).toBe(after);
  });

  it("uses the latest onDone callback, so finished jobs accumulate", async () => {
    const user = userEvent.setup();
    render(<JobTracker intervalMs={30} />);
    await screen.findByText("Finished: a");
    await user.click(screen.getByRole("button", { name: "Track b" }));
    expect(await screen.findByText("Finished: a, b")).toBeInTheDocument();
    await settle(100);
    expect(screen.getByText("Finished: a, b")).toBeInTheDocument();
  });

  it("polls at the given interval, not once per render", async () => {
    const user = userEvent.setup();
    render(<JobTracker intervalMs={30} />);
    await screen.findByText("a: done");
    await user.click(screen.getByRole("button", { name: "Track slow" }));
    await screen.findByText("slow: 10%");
    await settle(120);
    expect(requestCounts.slow).toBeGreaterThan(2);
    expect(requestCounts.slow).toBeLessThan(12);
  });

  it("stops polling the old job after switching", async () => {
    const user = userEvent.setup();
    render(<JobTracker intervalMs={30} />);
    await user.click(screen.getByRole("button", { name: "Track slow" }));
    await screen.findByText("slow: 10%");
    await user.click(screen.getByRole("button", { name: "Track b" }));
    await screen.findByText("b: done");
    const slowBefore = requestCounts.slow;
    await settle(150);
    expect(requestCounts.slow).toBe(slowBefore);
  });

  it("ignores a late response for the job that was left", async () => {
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    let entered = false;
    server.use(
      http.get("http://localhost/api/jobs/slow/progress", async () => {
        entered = true;
        await held;
        return HttpResponse.json({ jobId: "slow", percent: 10, phase: "running" });
      }),
    );
    const user = userEvent.setup();
    render(<JobTracker intervalMs={30} />);
    await screen.findByText("a: done");
    await user.click(screen.getByRole("button", { name: "Track slow" }));
    await waitFor(() => expect(entered).toBe(true));
    await user.click(screen.getByRole("button", { name: "Track b" }));
    await screen.findByText("b: done");
    release();
    await settle(60);
    expect(screen.getByText("b: done")).toBeInTheDocument();
    expect(screen.queryByText("slow: 10%")).not.toBeInTheDocument();
  });

  it("stops requests after unmount", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<JobTracker intervalMs={30} />);
    await user.click(screen.getByRole("button", { name: "Track slow" }));
    await screen.findByText("slow: 10%");
    unmount();
    await settle(40);
    const after = requestCounts.slow;
    await settle(150);
    expect(requestCounts.slow).toBe(after);
  });

  it("shows a typed error for a missing job and stops polling", async () => {
    const user = userEvent.setup();
    render(<JobTracker intervalMs={30} />);
    await user.click(screen.getByRole("button", { name: "Track missing" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Job not found");
    await settle(120);
    expect(requestCounts.missing).toBe(1);
  });

  it("shows the status for other failures", async () => {
    const user = userEvent.setup();
    render(<JobTracker intervalMs={30} />);
    await user.click(screen.getByRole("button", { name: "Track broken" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Job error (500)");
    expect(screen.queryByText(/Finished: broken/)).not.toBeInTheDocument();
  });
});
