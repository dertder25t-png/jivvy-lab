import type { OpenAccountPayload, OpenedAccount } from "./types";

interface LegacyPayload {
  iban: string;
  kind: string;
  nickname: string;
}

export async function openAccount(payload: LegacyPayload): Promise<OpenedAccount> {
  const body: OpenAccountPayload = payload;
  const res = await fetch("http://localhost/api/accounts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Could not open account (${res.status})`);
  const opened: OpenedAccount = await res.json();
  return opened;
}

export async function fetchAccountsByKind(kind: string): Promise<OpenedAccount[]> {
  const res = await fetch(`http://localhost/api/accounts?kind=${kind}`);
  if (!res.ok) throw new Error(`Could not list accounts (${res.status})`);
  const accounts: OpenedAccount[] = await res.json();
  return accounts;
}
