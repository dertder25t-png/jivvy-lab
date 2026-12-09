import type { PlanChange } from "./types";

function isRecord(raw: unknown): raw is Record<string, unknown> {
  return typeof raw === "object" && raw !== null && !Array.isArray(raw);
}

function parseChange(raw: unknown): PlanChange | null {
  if (!isRecord(raw)) return null;
  const { kind, id } = raw;
  if (typeof id !== "string") return null;
  if (kind === "upgrade") {
    const { from, to } = raw;
    return typeof from === "string" && typeof to === "string" ? { kind, id, from, to } : null;
  }
  if (kind === "downgrade") {
    const { from, to, effectiveOn } = raw;
    return typeof from === "string" && typeof to === "string" && typeof effectiveOn === "string"
      ? { kind, id, from, to, effectiveOn }
      : null;
  }
  if (kind === "cancel") {
    const { reason } = raw;
    return typeof reason === "string" ? { kind, id, reason } : null;
  }
  if (kind === "pause") {
    const { resumeOn } = raw;
    return typeof resumeOn === "string" ? { kind, id, resumeOn } : null;
  }
  return null;
}

export function parsePlanChanges(raw: unknown): PlanChange[] {
  if (!Array.isArray(raw)) return [];
  const out: PlanChange[] = [];
  for (const item of raw) {
    const c = parseChange(item);
    if (c) out.push(c);
  }
  return out;
}

export function readCurrentPlan(raw: unknown): string {
  if (isRecord(raw) && typeof raw.currentPlan === "string" && raw.currentPlan !== "") return raw.currentPlan;
  return "unknown";
}
