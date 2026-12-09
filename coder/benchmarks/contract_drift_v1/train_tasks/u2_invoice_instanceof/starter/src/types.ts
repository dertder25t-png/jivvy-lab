export interface Invoice {
  id: number;
  customer: string;
  total: number;
}

/** Thrown by the API layer when the server answers with a non-2xx status. */
export class InvoiceError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "InvoiceError";
    this.status = status;
  }
}
