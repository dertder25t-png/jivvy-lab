import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { OpenAccountForm } from "./Component";
import { server } from "./mocks/server";

interface Calls {
  opens: unknown[];
  lists: (string | null)[];
}

function mockApi(): Calls {
  const calls: Calls = { opens: [], lists: [] };
  server.use(
    http.post("http://localhost/api/accounts", async ({ request }) => {
      calls.opens.push(await request.json());
      return HttpResponse.json({ accountId: "acc_9", iban: "GB82WEST12345698765432" });
    }),
    http.get("http://localhost/api/accounts", ({ request }) => {
      calls.lists.push(new URL(request.url).searchParams.get("kind"));
      return HttpResponse.json([
        { accountId: "acc_1", iban: "DE89370400440532013000" },
        { accountId: "acc_9", iban: "GB82WEST12345698765432" },
      ]);
    }),
  );
  return calls;
}

async function fill(iban: string, kind: string, nickname = "") {
  const user = userEvent.setup();
  render(<OpenAccountForm />);
  if (iban !== "") await user.type(screen.getByLabelText("IBAN"), iban);
  if (kind !== "") await user.type(screen.getByLabelText("Account kind"), kind);
  if (nickname !== "") await user.type(screen.getByLabelText("Nickname"), nickname);
  await user.click(screen.getByRole("button", { name: "Open account" }));
}

describe("OpenAccountForm", () => {
  it("opens an account with a normalised iban and a validated kind", async () => {
    const calls = mockApi();
    await fill("gb82 west 1234 5698 7654 32", " Savings ", " Rainy day ");
    expect(await screen.findByText("Opened acc_9 (2 savings total)")).toBeInTheDocument();
    expect(calls.opens).toEqual([{ iban: "GB82WEST12345698765432", kind: "savings", nickname: "Rainy day" }]);
    expect(calls.lists).toEqual(["savings"]);
  });

  it.each(["", "GB82", "1234WEST12345698765432", "GB82-WEST-1234"])("rejects iban %j without any request", async (iban) => {
    const calls = mockApi();
    await fill(iban, "checking");
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid IBAN");
    expect(calls.opens).toEqual([]);
    expect(calls.lists).toEqual([]);
  });

  it.each(["current", "", "check ing"])("rejects account kind %j without any request", async (kind) => {
    const calls = mockApi();
    await fill("DE89370400440532013000", kind);
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid account kind");
    expect(calls.opens).toEqual([]);
    expect(calls.lists).toEqual([]);
  });

  it("reports a rejected open request and skips the listing", async () => {
    const calls = mockApi();
    server.use(http.post("http://localhost/api/accounts", () => new HttpResponse(null, { status: 422 })));
    await fill("DE89370400440532013000", "business");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not open account (422)");
    expect(calls.lists).toEqual([]);
  });

  it("reports a failed listing", async () => {
    mockApi();
    server.use(http.get("http://localhost/api/accounts", () => new HttpResponse(null, { status: 500 })));
    await fill("DE89370400440532013000", "business");
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not list accounts (500)");
  });
});
