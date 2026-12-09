import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { PlaylistView } from "./PlaylistView";
import { PLAYLIST_URL, server } from "./mocks/server";

const reply = (status: number, headers: Record<string, string> = {}) =>
  http.get(PLAYLIST_URL, () => HttpResponse.json({ error: "x" }, { status, headers }), { once: true });

describe("PlaylistView", () => {
  it("renders the playlist", async () => {
    render(<PlaylistView />);
    expect(await screen.findByRole("heading", { name: "Morning Mix" })).toBeInTheDocument();
    expect(screen.getByText("Coffee Break")).toBeInTheDocument();
  });

  it("404 says the playlist was not found and has no retry button", async () => {
    server.use(reply(404));
    render(<PlaylistView />);
    expect(await screen.findByText(/playlist not found/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("503 shows the Retry-After seconds and retry recovers", async () => {
    server.use(reply(503, { "Retry-After": "9" }));
    const user = userEvent.setup();
    render(<PlaylistView />);
    expect(await screen.findByText(/busy, try again in 9 seconds/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Sunrise")).toBeInTheDocument();
    expect(screen.queryByText(/busy/i)).not.toBeInTheDocument();
  });

  it("503 without Retry-After says 'Busy, try again shortly'", async () => {
    server.use(reply(503));
    render(<PlaylistView />);
    expect(await screen.findByText(/busy, try again shortly/i)).toBeInTheDocument();
    expect(screen.queryByText(/NaN|null|undefined/)).not.toBeInTheDocument();
  });

  it("other statuses show 'Could not load playlist' with retry", async () => {
    server.use(reply(500));
    const user = userEvent.setup();
    render(<PlaylistView />);
    expect(await screen.findByText(/could not load playlist/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Sunrise")).toBeInTheDocument();
  });

  it("handles 503 then 404 then success across retries", async () => {
    server.use(reply(404));
    server.use(reply(503, { "Retry-After": "4" }));
    const user = userEvent.setup();
    render(<PlaylistView />);
    expect(await screen.findByText(/4 seconds/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText(/playlist not found/i)).toBeInTheDocument();
    expect(screen.queryByText(/busy/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });
});
