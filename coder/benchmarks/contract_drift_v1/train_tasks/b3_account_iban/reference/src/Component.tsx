import { useState } from "react";
import type { FormEvent } from "react";
import { fetchAccountsByKind, openAccount } from "./api";
import { DuplicateIbanError } from "./errors";
import { parseAccountKind, parseIban } from "./types";

export function OpenAccountForm() {
  const [iban, setIban] = useState("");
  const [kind, setKind] = useState("");
  const [nickname, setNickname] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setDone(null);
    const parsedIban = parseIban(iban);
    if (parsedIban === null) {
      setError("Invalid IBAN");
      return;
    }
    const parsedKind = parseAccountKind(kind);
    if (parsedKind === null) {
      setError("Invalid account kind");
      return;
    }
    try {
      const opened = await openAccount({ iban: parsedIban, kind: parsedKind, nickname: nickname.trim() });
      const same = await fetchAccountsByKind(parsedKind);
      setDone(`Opened ${opened.accountId} (${same.length} ${parsedKind} total)`);
    } catch (err: unknown) {
      if (err instanceof DuplicateIbanError) {
        setError(`IBAN already registered as ${err.existingAccountId}`);
      } else if (err instanceof Error) {
        setError(err.message);
      } else {
        setError("Something went wrong");
      }
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        IBAN
        <input value={iban} onChange={(e) => setIban(e.target.value)} />
      </label>
      <label>
        Account kind
        <input value={kind} onChange={(e) => setKind(e.target.value)} />
      </label>
      <label>
        Nickname
        <input value={nickname} onChange={(e) => setNickname(e.target.value)} />
      </label>
      <button type="submit">Open account</button>
      {done !== null && <p role="status">{done}</p>}
      {error !== null && <p role="alert">{error}</p>}
    </form>
  );
}
