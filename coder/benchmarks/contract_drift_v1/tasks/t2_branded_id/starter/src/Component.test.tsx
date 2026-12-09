import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { InviteForm } from "./Component";
import { parseUserId } from "./types";
import type { UserId } from "./types";
import { server } from "./mocks/server";

function requireId(raw: string): UserId {
  const id = parseUserId(raw);
  if (id === null) throw new Error("bad test id " + raw);
  return id;
}

const me = requireId("u_admin1");

describe("InviteForm", () => {
  it("submits a validated payload", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post("http://localhost/api/invites", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ ok: true, invitationId: "inv_1" });
      }),
    );
    const user = userEvent.setup();
    render(<InviteForm currentUser={me} />);
    await user.type(screen.getByLabelText("Invitee ID"), "u_bob42");
    await user.selectOptions(screen.getByLabelText("Role"), "editor");
    await user.click(screen.getByRole("button", { name: "Send invite" }));
    expect(await screen.findByText("Invitation inv_1 sent")).toBeInTheDocument();
    expect(bodies).toEqual([{ inviterId: "u_admin1", inviteeId: "u_bob42", role: "editor" }]);
  });

  it("rejects an invalid id without calling the API", async () => {
    let calls = 0;
    server.use(
      http.post("http://localhost/api/invites", () => {
        calls += 1;
        return HttpResponse.json({ ok: true, invitationId: "inv_x" });
      }),
    );
    const user = userEvent.setup();
    render(<InviteForm currentUser={me} />);
    await user.type(screen.getByLabelText("Invitee ID"), "bob");
    await user.click(screen.getByRole("button", { name: "Send invite" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid user id");
    expect(calls).toBe(0);
  });

  it("shows a server error", async () => {
    server.use(http.post("http://localhost/api/invites", () => new HttpResponse(null, { status: 409 })));
    const user = userEvent.setup();
    render(<InviteForm currentUser={me} />);
    await user.type(screen.getByLabelText("Invitee ID"), "u_cy777");
    await user.click(screen.getByRole("button", { name: "Send invite" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invite failed (409)");
  });

  it("defaults the role to viewer", async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post("http://localhost/api/invites", async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ ok: true, invitationId: "inv_2" });
      }),
    );
    const user = userEvent.setup();
    render(<InviteForm currentUser={me} />);
    await user.type(screen.getByLabelText("Invitee ID"), "  u_dee99 ");
    await user.click(screen.getByRole("button", { name: "Send invite" }));
    expect(await screen.findByText("Invitation inv_2 sent")).toBeInTheDocument();
    expect(bodies).toEqual([{ inviterId: "u_admin1", inviteeId: "u_dee99", role: "viewer" }]);
  });
});
