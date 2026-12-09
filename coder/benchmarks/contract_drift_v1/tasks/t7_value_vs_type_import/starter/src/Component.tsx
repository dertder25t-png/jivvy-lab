import { useEffect, useState } from "react";
import { convertBalance, fetchBalance } from "./api";
import { describeAmount } from "./format";
import type { Currency, Money } from "./types";

export function Wallet() {
  const [balance, setBalance] = useState<Money | null>(null);
  const [converted, setConverted] = useState<Money | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchBalance().then(setBalance, (e: unknown) => setError(e instanceof Error ? e.message : "error"));
  }, []);

  if (error) return <p role="alert">{error}</p>;
  if (!balance) return <p>Loading…</p>;
  return (
    <section>
      <p>Balance: {describeAmount(balance)}</p>
      <button onClick={() => setBalance(balance.add(Money.fromMajor(10, balance.currency)))}>Deposit 10</button>
      {Object.values(Currency).map((c) => (
        <button key={c} onClick={() => convertBalance(balance, c).then(setConverted)}>
          Convert to {c}
        </button>
      ))}
      {converted && <p>Converted: {describeAmount(converted)}</p>}
    </section>
  );
}
