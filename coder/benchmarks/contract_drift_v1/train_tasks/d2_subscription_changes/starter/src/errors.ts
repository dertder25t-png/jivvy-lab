export class PlanConflictError extends Error {
  readonly currentPlan: string;

  constructor(currentPlan: string) {
    super(`Plan conflict: ${currentPlan}`);
    this.name = "PlanConflictError";
    this.currentPlan = currentPlan;
  }
}
