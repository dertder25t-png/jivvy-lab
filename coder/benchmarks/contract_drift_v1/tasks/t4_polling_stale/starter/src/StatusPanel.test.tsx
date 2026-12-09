import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { StatusPanel } from "./StatusPanel";
import { requestCounts, resetCounts } from "./mocks/server";

/** Let real time pass (inside act) so intervals and responses can fire. */
const settle = (ms: number) =>
  act(async () => {
    await new Promise<void>((r) => setTimeout(r, ms));
  });

beforeEach(() => resetCounts());

describe("StatusPanel polling", () => {
  it("keeps polling and shows fresh values", async () => {
    render(<StatusPanel intervalMs={30} />);
    expect(await screen.findByText(/Item a: count 3/)).toBeInTheDocument();
  });

  it("stops polling the old id and polls the new id after switching", async () => {
    const user = userEvent.setup();
    render(<StatusPanel intervalMs={30} />);
    await screen.findByText(/Item a: count 2/);
    await user.click(screen.getByRole("button", { name: "Show b" }));
    expect(await screen.findByText(/Item b: count/)).toBeInTheDocument();
    const aBefore = requestCounts.a;
    await settle(150);
    expect(requestCounts.a).toBe(aBefore);
    expect(requestCounts.b).toBeGreaterThan(2);
  });

  it("stops requests while paused and resumes afterwards", async () => {
    const user = userEvent.setup();
    render(<StatusPanel intervalMs={30} />);
    await screen.findByText(/Item a: count 2/);
    await user.click(screen.getByRole("button", { name: "Pause" }));
    await settle(60);
    const paused = requestCounts.a;
    await settle(150);
    expect(requestCounts.a).toBe(paused);
    await user.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(requestCounts.a).toBeGreaterThan(paused + 1));
  });

  it("stops requests after unmount", async () => {
    const { unmount } = render(<StatusPanel intervalMs={30} />);
    await screen.findByText(/Item a: count 2/);
    unmount();
    await settle(60);
    const after = requestCounts.a;
    await settle(150);
    expect(requestCounts.a).toBe(after);
  });
});
