export class FormLoadError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(`Form request failed with status ${status}`);
    this.name = "FormLoadError";
    this.status = status;
  }
}
