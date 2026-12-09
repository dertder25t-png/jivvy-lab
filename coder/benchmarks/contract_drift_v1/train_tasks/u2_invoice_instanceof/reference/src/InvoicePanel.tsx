import { useEffect, useState } from "react";
import { fetchInvoice } from "./api";
import { InvoiceError } from "./types";
import type { Invoice } from "./types";

export function InvoicePanel() {
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      try {
        setInvoice(await fetchInvoice());
      } catch (err: unknown) {
        if (err instanceof InvoiceError) setError(`Invoice problem (${err.status}): ${err.message}`);
        else setError("Unexpected failure");
      }
    }
    void load();
  }, []);

  if (error !== null) return <p role="alert">{error}</p>;
  if (invoice === null) return <p>Loading…</p>;
  return (
    <p>
      {invoice.customer}: {invoice.total}
    </p>
  );
}
