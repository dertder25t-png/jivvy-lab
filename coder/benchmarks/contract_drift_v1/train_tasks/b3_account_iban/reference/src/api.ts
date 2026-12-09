import { DuplicateIbanError } from "./errors";
import { parseIban } from "./types";
import type { AccountKind, OpenAccountPayload, OpenedAccount } from "./types";

async function readBody(res: Response): Promise<unknown> {
  try {
    return await res.json();
  } catch {
    return null;
  }
}

function parseAccount(raw: unknown): OpenedAccount | null {
  if (typeof raw !== "object" || raw === null) return null;
  if (!("accountId" in raw) || typeof raw.accountId !== "string") return null;
  if (!("iban" in raw) || typeof raw.iban !== "string") return null;
  const iban = parseIban(raw.iban);
  return iban === null ? null : { accountId: raw.accountId, iban };
}

export async function openAccount(payload: OpenAccountPayload): Promise<OpenedAccount> {
  const res = await fetch("http://localhost/api/accounts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await readBody(res);
  if (!res.ok) {
    if (
      res.status === 409 &&
      typeof body === "object" &&
      body !== null &&
      "code" in body &&
      body.code === "duplicate_iban" &&
      "accountId" in body &&
      typeof body.accountId === "string"
    ) {
      throw new DuplicateIbanError(body.accountId);
    }
    throw new Error(`Could not open account (${res.status})`);
  }
  const opened = parseAccount(body);
  if (opened === null) throw new Error("Malformed account response");
  return opened;
}

export async function fetchAccountsByKind(kind: AccountKind): Promise<OpenedAccount[]> {
  const res = await fetch(`http://localhost/api/accounts?kind=${kind}`);
  if (!res.ok) throw new Error(`Could not list accounts (${res.status})`);
  const body: unknown = await res.json();
  if (!Array.isArray(body)) throw new Error("Malformed account list");
  const accounts: OpenedAccount[] = [];
  for (const entry of body) {
    const account = parseAccount(entry);
    if (account === null) throw new Error("Malformed account list");
    accounts.push(account);
  }
  return accounts;
}
