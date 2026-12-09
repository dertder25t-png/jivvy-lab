import { useState } from "react";
import type { FormEvent } from "react";
import { createCoupon, fetchCouponStatus } from "./api";

export function CouponForm() {
  const [code, setCode] = useState("");
  const [maxUses, setMaxUses] = useState("");
  const [minutes, setMinutes] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    setDone(null);
    try {
      const trimmed = code.trim();
      await createCoupon({ code: trimmed, maxUses: Number(maxUses), validMinutes: Number(minutes) });
      const status = await fetchCouponStatus(trimmed);
      setDone(`Coupon ${status.code}: ${status.usesLeft} uses left, expires in ${status.expiresInMinutes} min`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Code
        <input value={code} onChange={(e) => setCode(e.target.value)} />
      </label>
      <label>
        Max uses
        <input value={maxUses} onChange={(e) => setMaxUses(e.target.value)} />
      </label>
      <label>
        Valid minutes
        <input value={minutes} onChange={(e) => setMinutes(e.target.value)} />
      </label>
      <button type="submit">Create coupon</button>
      {done !== null && <p role="status">{done}</p>}
      {error !== null && <p role="alert">{error}</p>}
    </form>
  );
}
