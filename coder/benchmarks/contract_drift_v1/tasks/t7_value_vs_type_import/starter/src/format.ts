import type { Money } from "./types";
import { CURRENCY_INFO, CurrencyInfo } from "./types";
import type { Currency } from "./types";

export function formatMoney(m: Money): string {
  const info: CurrencyInfo = CURRENCY_INFO[m.currency];
  const text = m.toMajor().toLocaleString("en-US", {
    minimumFractionDigits: info.decimals,
    maximumFractionDigits: info.decimals,
  });
  return `${info.symbol}${text}`;
}

export function describeAmount(value: Money | number, fallback: Currency = Currency.USD): string {
  if (value instanceof Money) return formatMoney(value);
  return formatMoney(Money.fromMajor(value, fallback));
}
