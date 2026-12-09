import { Currency, Money } from "./types";
import type { RateResponse } from "./types";

function isCurrency(value: unknown): value is Currency {
  return Object.values(Currency).some((c) => c === value);
}

export async function fetchBalance(): Promise<Money> {
  const res = await fetch("http://localhost/api/wallet/balance");
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const body: unknown = await res.json();
  if (typeof body !== "object" || body === null || !("minor" in body) || !("currency" in body)) {
    throw new Error("Bad balance");
  }
  if (typeof body.minor !== "number" || !isCurrency(body.currency)) throw new Error("Unknown currency");
  return new Money(body.minor, body.currency);
}

export async function fetchRate(from: Currency, to: Currency): Promise<RateResponse> {
  const res = await fetch(`http://localhost/api/rates?from=${from}&to=${to}`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const body: unknown = await res.json();
  if (
    typeof body !== "object" || body === null || !("rate" in body) || typeof body.rate !== "number"
  ) {
    throw new Error("Bad rate");
  }
  return { from, to, rate: body.rate };
}

export async function convertBalance(money: Money, to: Currency): Promise<Money> {
  const { rate } = await fetchRate(money.currency, to);
  return money.convert(rate, to);
}
