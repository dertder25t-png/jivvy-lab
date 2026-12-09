import type { CouponCode, CouponDraft, CouponStatus } from "./types";

export async function createCoupon(draft: CouponDraft): Promise<void> {
  const res = await fetch("http://localhost/api/coupons", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(draft),
  });
  if (!res.ok) throw new Error(`Could not create coupon (${res.status})`);
}

export async function fetchCouponStatus(code: CouponCode): Promise<CouponStatus> {
  const res = await fetch(`http://localhost/api/coupons/${code}`);
  if (!res.ok) throw new Error(`Could not load coupon (${res.status})`);
  const status: CouponStatus = await res.json();
  return status;
}
