import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it } from "vitest";
import { PresencePanel } from "./PresencePanel";
import { requestCounts, resetCounts, server } from "./mocks/server";

/** Let real time pass (inside act) so intervals and responses can fire. */
const settle = (ms: number) =>
  act(async () => {
    await new Promise<void>((r) => setTimeout(r, ms));
  });

beforeEach(() => resetCounts());

describe("PresencePanel", () => {
  it("keeps polling and shows fresh values", async () => {
    render(<PresencePanel intervalMs={30} />);
    expect(await screen.findByText("lobby: n3")).toBeInTheDocument();
  });

  it("stops polling the old room and polls the new room after switching", async () => {
    const user = userEvent.setup();
    render(<PresencePanel intervalMs={30} />);
    await screen.findByText("lobby: n2");
    await user.click(screen.getByRole("button", { name: "Support" }));
    expect(await screen.findByText(/^support: n\d+$/)).toBeInTheDocument();
    const lobbyBefore = requestCounts.lobby;
    await settle(150);
    expect(requestCounts.lobby).toBe(lobbyBefore);
    expect(requestCounts.support).toBeGreaterThan(2);
  });

  it("ignores a late response for the room that was left", async () => {
    let lobbyCalls = 0;
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      http.get("http://localhost/api/rooms/:room/presence", async ({ params }) => {
        const room = String(params.room);
        if (room === "lobby") {
          lobbyCalls += 1;
          if (lobbyCalls === 2) await held;
          return HttpResponse.json({ room, online: [`late${lobbyCalls}`] });
        }
        return HttpResponse.json({ room, online: ["sam"] });
      }),
    );
    const user = userEvent.setup();
    render(<PresencePanel intervalMs={30} />);
    await screen.findByText("lobby: late1");
    await waitFor(() => expect(lobbyCalls).toBeGreaterThanOrEqual(2));
    await user.click(screen.getByRole("button", { name: "Support" }));
    expect(await screen.findByText("support: sam")).toBeInTheDocument();
    release();
    await settle(60);
    expect(screen.getByText("support: sam")).toBeInTheDocument();
    expect(screen.queryByText(/^lobby:/)).not.toBeInTheDocument();
  });

  it("stops requests while paused and resumes afterwards", async () => {
    const user = userEvent.setup();
    render(<PresencePanel intervalMs={30} />);
    await screen.findByText("lobby: n2");
    await user.click(screen.getByRole("button", { name: "Pause" }));
    await settle(60);
    const paused = requestCounts.lobby;
    await settle(150);
    expect(requestCounts.lobby).toBe(paused);
    await user.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(requestCounts.lobby).toBeGreaterThan(paused + 1));
  });

  it("stops requests after unmount", async () => {
    const { unmount } = render(<PresencePanel intervalMs={30} />);
    await screen.findByText("lobby: n2");
    unmount();
    await settle(60);
    const after = requestCounts.lobby;
    await settle(150);
    expect(requestCounts.lobby).toBe(after);
  });

  it("shows a typed error with the status, then recovers on the next poll", async () => {
    let calls = 0;
    server.use(
      http.get("http://localhost/api/rooms/:room/presence", ({ params }) => {
        calls += 1;
        if (calls <= 2) return new HttpResponse(null, { status: 503 });
        return HttpResponse.json({ room: String(params.room), online: ["back"] });
      }),
    );
    render(<PresencePanel intervalMs={30} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Presence unavailable (503)");
    expect(await screen.findByText("lobby: back")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
