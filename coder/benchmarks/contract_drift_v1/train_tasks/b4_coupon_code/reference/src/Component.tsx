import { useState } from "react";
import type { FormEvent } from "react";
import { createCoupon, fetchCouponStatus } from "./api";
import { parseCouponCode, parsePositiveInt } from "./types";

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
    const couponCode = parseCouponCode(code.trim());
    if (couponCode === null) {
      setError("Invalid coupon code");
      return;
    }
    const uses = parsePositiveInt(maxUses.trim());
    if (uses === null) {
      setError("Max uses must be a positive whole number");
      return;
    }
    const validMinutes = parsePositiveInt(minutes.trim());
    if (validMinutes === null) {
      setError("Valid minutes must be a positive whole number");
      return;
    }
    try {
      await createCoupon({ code: couponCode, maxUses: uses, validMinutes });
      const status = await fetchCouponStatus(couponCode);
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
