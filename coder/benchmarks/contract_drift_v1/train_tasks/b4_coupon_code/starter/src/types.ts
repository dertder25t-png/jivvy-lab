export type CouponCode = string & { readonly __brand: "CouponCode" };
export type PositiveInt = number & { readonly __brand: "PositiveInt" };

export function parseCouponCode(raw: string): CouponCode | null {
  return /^[A-Z]{3,8}\d{2}$/.test(raw) ? (raw as CouponCode) : null;
}

export function parsePositiveInt(raw: string): PositiveInt | null {
  if (!/^[1-9]\d*$/.test(raw)) return null;
  const n = Number(raw);
  return Number.isSafeInteger(n) ? (n as PositiveInt) : null;
}

export interface CouponDraft {
  code: CouponCode;
  maxUses: PositiveInt;
  validMinutes: PositiveInt;
}

export interface CouponStatus {
  code: CouponCode;
  usesLeft: number;
  expiresInMinutes: number;
}
