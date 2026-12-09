import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { Wallet } from "./Component";
import { describeAmount, formatMoney } from "./format";
import { BALANCE_URL, RATES_URL, server } from "./mocks/server";
import { Currency, Money } from "./types";

describe("format", () => {
  it("formats Money by currency decimals with grouping", () => {
    expect(formatMoney(new Money(123450, Currency.USD))).toBe("$1,234.50");
    expect(formatMoney(new Money(99, Currency.EUR))).toBe("€0.99");
    expect(formatMoney(new Money(1235, Currency.JPY))).toBe("¥1,235");
  });

  it("describeAmount distinguishes Money instances from plain numbers", () => {
    expect(describeAmount(new Money(500, Currency.EUR))).toBe("€5.00");
    expect(describeAmount(7.5)).toBe("$7.50");
    expect(describeAmount(1200, Currency.JPY)).toBe("¥1,200");
  });
});

describe("Wallet", () => {
  it("renders the formatted balance", async () => {
    render(<Wallet />);
    expect(await screen.findByText("Balance: $1,234.50")).toBeInTheDocument();
  });

  it("deposits via Money.add and re-renders", async () => {
    const user = userEvent.setup();
    render(<Wallet />);
    await user.click(await screen.findByRole("button", { name: "Deposit 10" }));
    expect(await screen.findByText("Balance: $1,244.50")).toBeInTheDocument();
  });

  it("converts through the MSW rate endpoint", async () => {
    const user = userEvent.setup();
    render(<Wallet />);
    await user.click(await screen.findByRole("button", { name: "Convert to EUR" }));
    expect(await screen.findByText("Converted: €1,135.74")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Convert to JPY" }));
    expect(await screen.findByText("Converted: ¥185,175")).toBeInTheDocument();
  });

  it("sends the balance currency as 'from' in the rate request", async () => {
    const seen: string[] = [];
    server.use(
      http.get(BALANCE_URL, () => HttpResponse.json({ minor: 2000, currency: "EUR" })),
      http.get(RATES_URL, ({ request }) => {
        seen.push(new URL(request.url).search);
        return HttpResponse.json({ from: "EUR", to: "USD", rate: 1.1 });
      }),
    );
    const user = userEvent.setup();
    render(<Wallet />);
    expect(await screen.findByText("Balance: €20.00")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Convert to USD" }));
    expect(await screen.findByText("Converted: $22.00")).toBeInTheDocument();
    expect(seen).toEqual(["?from=EUR&to=USD"]);
  });

  it("shows 'Unknown currency' for an unsupported currency code", async () => {
    server.use(http.get(BALANCE_URL, () => HttpResponse.json({ minor: 100, currency: "XYZ" })));
    render(<Wallet />);
    expect(await screen.findByText("Unknown currency")).toBeInTheDocument();
  });
});
