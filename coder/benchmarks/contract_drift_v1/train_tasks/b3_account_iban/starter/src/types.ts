export type Iban = string & { readonly __brand: "Iban" };

export function parseIban(raw: string): Iban | null {
  const compact = raw.replace(/\s+/g, "").toUpperCase();
  return /^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$/.test(compact) ? (compact as Iban) : null;
}

export type AccountKind = "checking" | "savings" | "business";

export function parseAccountKind(raw: string): AccountKind | null {
  const kind = raw.trim().toLowerCase();
  return kind === "checking" || kind === "savings" || kind === "business" ? kind : null;
}

export interface OpenAccountPayload {
  iban: Iban;
  kind: AccountKind;
  nickname: string;
}

export interface OpenedAccount {
  accountId: string;
  iban: Iban;
}
