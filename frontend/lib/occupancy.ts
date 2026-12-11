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

export function getOccupancy(admissions: Admission[]) {
  const boundaries = new Map<number, number>();
  for (const { start, end } of admissions) {
    if (!(start < end)) continue;
    boundaries.set(start, (boundaries.get(start) ?? 0) + 1);
    boundaries.set(end, (boundaries.get(end) ?? 0) - 1);
  }

  const segments: { start: number; end: number; count: number }[] = [];
  let count = 0;
  let peak = 0;
  let previous: number | undefined;
  for (const [time, delta] of [...boundaries].sort(([a], [b]) => a - b)) {
    if (delta === 0) continue;
    if (previous !== undefined && count > 0) segments.push({ start: previous, end: time, count });
    count += delta;
    peak = Math.max(peak, count);
    previous = time;
  }
  return { segments, peak };
}

const OCCUPANCY_STOPS = [
  { at: 0, color: [168, 162, 158] }, // stone-400
  { at: 0.33, color: [120, 113, 108] }, // stone-500
  { at: 0.67, color: [68, 64, 60] }, // stone-700
  { at: 1, color: [28, 25, 23] }, // chart ink
];

export const EMPTY_OCCUPANCY_COLOR = "#e7e5e4";

export function occupancyColor(count: number, peak: number): string {
  if (count <= 0) return EMPTY_OCCUPANCY_COLOR;
  const level = peak > 1 ? Math.min(1, (count - 1) / (peak - 1)) : 0;
  const next = OCCUPANCY_STOPS.findIndex(({ at }) => at >= level);
  const right = OCCUPANCY_STOPS[next];
  const left = OCCUPANCY_STOPS[next - 1];
  if (!left) return `rgb(${right.color.join(", ")})`;
  const share = (level - left.at) / (right.at - left.at);
  const color = right.color.map((channel, index) => Math.round(left.color[index] + share * (channel - left.color[index])));
  return `rgb(${color.join(", ")})`;
}
