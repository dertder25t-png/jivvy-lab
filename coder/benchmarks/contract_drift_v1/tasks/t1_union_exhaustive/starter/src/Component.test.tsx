import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { NotificationList } from "./Component";
import { reducer } from "./reducer";
import { initialState } from "./types";
import type { Notification } from "./types";
import { sample, server } from "./mocks/server";

describe("NotificationList", () => {
  it("renders message and mention notifications", async () => {
    render(<NotificationList />);
    expect(await screen.findByText("Ana: lunch?")).toBeInTheDocument();
    expect(await screen.findByText("Bo mentioned you in #dev")).toBeInTheDocument();
  });

  it("renders reaction notifications", async () => {
    render(<NotificationList />);
    expect(await screen.findByText("Cy reacted with 🎉")).toBeInTheDocument();
  });

  it("does not count reactions as unread", async () => {
    render(<NotificationList />);
    expect(await screen.findByText("Unread: 2")).toBeInTheDocument();
  });

  it("dismissing a message lowers unread, dismissing a reaction does not", async () => {
    const user = userEvent.setup();
    render(<NotificationList />);
    await screen.findByText("Unread: 2");
    await user.click(screen.getByRole("button", { name: "Dismiss n3" }));
    expect(await screen.findByText("Unread: 2")).toBeInTheDocument();
    expect(screen.queryByText("Cy reacted with 🎉")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dismiss n1" }));
    expect(await screen.findByText("Unread: 1")).toBeInTheDocument();
  });

  it("shows only reactions with zero unread", async () => {
    const only: Notification[] = [{ kind: "reaction", id: "r1", by: "Di", emoji: "👍" }];
    server.use(http.get("http://localhost/api/notifications", () => HttpResponse.json(only)));
    render(<NotificationList />);
    expect(await screen.findByText("Di reacted with 👍")).toBeInTheDocument();
    expect(screen.getByText("Unread: 0")).toBeInTheDocument();
  });
});

describe("reducer", () => {
  it("loaded computes unread excluding reactions", () => {
    const s = reducer(initialState, { type: "loaded", items: sample });
    expect(s.unread).toBe(2);
    expect(s.items).toHaveLength(3);
  });

  it("dismiss removes the item and recomputes unread", () => {
    const loaded = reducer(initialState, { type: "loaded", items: sample });
    expect(reducer(loaded, { type: "dismiss", id: "n2" }).unread).toBe(1);
    expect(reducer(loaded, { type: "dismiss", id: "n3" }).unread).toBe(2);
  });
});
