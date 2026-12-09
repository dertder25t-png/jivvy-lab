import type { CouponDraft, CouponStatus } from "./types";

interface RawDraft {
  code: string;
  maxUses: number;
  validMinutes: number;
}

export async function createCoupon(draft: RawDraft): Promise<void> {
  const body: CouponDraft = draft;
  const res = await fetch("http://localhost/api/coupons", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`Could not create coupon (${res.status})`);
}

export async function fetchCouponStatus(code: string): Promise<CouponStatus> {
  const res = await fetch(`http://localhost/api/coupons/${code}`);
  if (!res.ok) throw new Error(`Could not load coupon (${res.status})`);
  const status: CouponStatus = await res.json();
  return status;
}
