export const Currency = {
  USD: "USD",
  EUR: "EUR",
  JPY: "JPY",
} as const;
export type Currency = (typeof Currency)[keyof typeof Currency];

export interface CurrencyInfo {
  symbol: string;
  decimals: number;
}

export const CURRENCY_INFO = {
  USD: { symbol: "$", decimals: 2 },
  EUR: { symbol: "€", decimals: 2 },
  JPY: { symbol: "¥", decimals: 0 },
} as const satisfies Record<Currency, CurrencyInfo>;

export interface RateResponse {
  from: Currency;
  to: Currency;
  rate: number;
}

/** Immutable amount stored in minor units (cents, or yen for JPY). */
export class Money {
  constructor(
    readonly minor: number,
    readonly currency: Currency,
  ) {}

  static fromMajor(major: number, currency: Currency): Money {
    return new Money(Math.round(major * 10 ** CURRENCY_INFO[currency].decimals), currency);
  }

  toMajor(): number {
    return this.minor / 10 ** CURRENCY_INFO[this.currency].decimals;
  }

  add(other: Money): Money {
    if (other.currency !== this.currency) throw new Error("Currency mismatch");
    return new Money(this.minor + other.minor, this.currency);
  }

  convert(rate: number, to: Currency): Money {
    return Money.fromMajor(this.toMajor() * rate, to);
  }
}
