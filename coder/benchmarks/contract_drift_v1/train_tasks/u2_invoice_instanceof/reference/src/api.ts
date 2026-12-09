import { InvoiceError } from "./types";
import type { Invoice } from "./types";

export async function fetchInvoice(): Promise<Invoice> {
  const res = await fetch("http://localhost/api/invoice");
  if (!res.ok) throw new InvoiceError(res.status, res.status === 404 ? "Invoice not found" : "Invoice service failed");
  return res.json();
}
