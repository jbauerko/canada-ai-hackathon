import type { Decision } from "./types";

/**
 * A binary call for a risk that arrived without one: only the offline mock case, when the backend is unreachable.
 * The real threshold is the backend's INVESTIGATE_THRESHOLD; this mirrors its default so the mock still reads as a call.
 */
export const OFFLINE_THRESHOLD = 0.1;

export function fallbackDecision(probability: number): Decision {
  const flagged = probability >= OFFLINE_THRESHOLD;
  return { flagged, confidence: flagged ? probability : 1 - probability, probability, threshold: OFFLINE_THRESHOLD };
}
