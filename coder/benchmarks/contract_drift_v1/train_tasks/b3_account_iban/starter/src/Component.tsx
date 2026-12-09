import { useState } from "react";
import type { FormEvent } from "react";
import { fetchAccountsByKind, openAccount } from "./api";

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
    try {
      const opened = await openAccount({ iban: iban.trim(), kind: kind.trim(), nickname: nickname.trim() });
      const same = await fetchAccountsByKind(kind.trim());
      setDone(`Opened ${opened.accountId} (${same.length} ${kind.trim()} total)`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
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
