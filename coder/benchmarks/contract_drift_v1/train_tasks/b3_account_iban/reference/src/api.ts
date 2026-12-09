import type { AccountKind, OpenAccountPayload, OpenedAccount } from "./types";

export async function openAccount(payload: OpenAccountPayload): Promise<OpenedAccount> {
  const res = await fetch("http://localhost/api/accounts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(`Could not open account (${res.status})`);
  const opened: OpenedAccount = await res.json();
  return opened;
}

export async function fetchAccountsByKind(kind: AccountKind): Promise<OpenedAccount[]> {
  const res = await fetch(`http://localhost/api/accounts?kind=${kind}`);
  if (!res.ok) throw new Error(`Could not list accounts (${res.status})`);
  const accounts: OpenedAccount[] = await res.json();
  return accounts;
}
