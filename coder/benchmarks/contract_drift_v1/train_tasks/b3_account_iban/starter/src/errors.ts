export class DuplicateIbanError extends Error {
  readonly existingAccountId: string;

  constructor(existingAccountId: string) {
    super("IBAN already registered");
    this.name = "DuplicateIbanError";
    this.existingAccountId = existingAccountId;
  }
}
