import type { AdmissionWindow } from "./types";

export function admissionTimes(windows: AdmissionWindow[]) {
  return windows.map(({ case_id, starts_at, ends_at }) => ({
    caseId: case_id,
    start: Date.parse(starts_at),
    end: Date.parse(ends_at),
  }));
}

type Admission = ReturnType<typeof admissionTimes>[number];

export function latestAdmitted(admissions: Admission[], asOf: number | null): string | null {
  if (asOf === null) return null;
  let latest: Admission | undefined;
  for (const admission of admissions) {
    if (admission.start <= asOf && asOf < admission.end && (!latest || admission.start > latest.start)) {
      latest = admission;
    }
  }
  return latest?.caseId ?? null;
}

/** How many of the admissions' windows contain `asOf`-style moments is the
 *  sidebar's business now; this file keeps only the times themselves. */

