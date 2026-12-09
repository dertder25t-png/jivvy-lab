import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { TicketPanel } from "./TicketPanel";
import { TICKETS_URL, server } from "./mocks/server";

const status = (code: number, headers: Record<string, string> = {}) =>
  http.get(TICKETS_URL, () => HttpResponse.json({ message: "nope" }, { status: code, headers }), { once: true });

describe("TicketPanel", () => {
  it("renders tickets on success", async () => {
    render(<TicketPanel />);
    expect(await screen.findByText("Printer on fire")).toBeInTheDocument();
    expect(screen.getByText("Password reset")).toBeInTheDocument();
  });

  it("401 asks to sign in and offers no retry", async () => {
    server.use(status(401));
    render(<TicketPanel />);
    expect(await screen.findByText(/please sign in/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("429 shows the Retry-After seconds and recovers on retry", async () => {
    server.use(status(429, { "Retry-After": "12" }));
    const user = userEvent.setup();
    render(<TicketPanel />);
    expect(await screen.findByText(/try again in 12 seconds/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Printer on fire")).toBeInTheDocument();
    expect(screen.queryByText(/try again in/i)).not.toBeInTheDocument();
  });

  it("429 without a usable Retry-After falls back to 30 seconds", async () => {
    server.use(status(429, { "Retry-After": "soon" }));
    render(<TicketPanel />);
    expect(await screen.findByText(/try again in 30 seconds/i)).toBeInTheDocument();
  });

  it("500 shows a server error with retry, and success after retry", async () => {
    server.use(status(500));
    const user = userEvent.setup();
    render(<TicketPanel />);
    expect(await screen.findByText(/server error/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Password reset")).toBeInTheDocument();
    expect(screen.queryByText(/server error/i)).not.toBeInTheDocument();
  });

  it("walks through 429 -> 500 -> 401 -> 429 sequence with the right UI each time", async () => {
    server.use(status(429, { "Retry-After": "2" }));
    server.use(status(401));
    server.use(status(500));
    server.use(status(429, { "Retry-After": "5" }));
    const user = userEvent.setup();
    render(<TicketPanel />);
    expect(await screen.findByText(/try again in 5 seconds/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText(/server error/i)).toBeInTheDocument();
    expect(screen.queryByText(/try again in/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText(/please sign in/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /retry/i })).not.toBeInTheDocument();
  });

  it("another status (404) shows a generic message with retry", async () => {
    server.use(status(404));
    const user = userEvent.setup();
    render(<TicketPanel />);
    expect(await screen.findByText(/something went wrong/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByText("Printer on fire")).toBeInTheDocument();
  });
});
