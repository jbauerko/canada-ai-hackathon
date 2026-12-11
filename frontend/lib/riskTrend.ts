import type { Entry, ModelPrediction, Snapshot } from "./types";

export function isSignificantRiskChange(current: number, previous: number, threshold?: number): boolean {
  return Math.abs(current - previous) + 1e-9 >= 0.05 ||
    (threshold !== undefined && (current >= threshold - 1e-9) !== (previous >= threshold - 1e-9));
}
const HOUR_EPSILON = 0.00005; // Snapshot timestamps are rounded to four decimal places.

export const DRIVER_LABELS = {
  "Demographics": "scrubDemographics",
  "Presenting complaint": "scrubComplaint",
  "Medical history": "scrubComorbidities",
  "Admission reason": "scrubReasons",
  "ECG": "scrubEcg",
  "Vitals": "scrubVitals",
  "Troponin": "scrubTroponin",
  "Laboratory results": "scrubLabs",
  "Imaging orders": "scrubImaging",
  "Model baseline": "scrubModelBaseline",
} as const;

type DriverGroup = keyof typeof DRIVER_LABELS;

type Observation =
  | { hours: number; group: DriverGroup; text: string; note?: never }
  | { hours: number; group: null; text: string; note?: Entry };

interface EvidenceGroup {
  group: string | null;
  change: number | null; // Change in grouped TreeSHAP contribution, in percentage points.
  observations: Observation[];
}

export interface RiskMoment {
  prediction: ModelPrediction;
  previous?: ModelPrediction;
  change: number | null;
  significant: boolean;
  groups: EvidenceGroup[];
}

export function noteHour(note: Entry, snapshot: Snapshot): number {
  return (Date.parse(note.recorded_at ?? note.created_at) - Date.parse(snapshot.presentation_time)) / 3_600_000;
}

function observations(snapshot: Snapshot, entries: Entry[], pending: string): Observation[] {
  const result: Observation[] = [];
  if (snapshot.complaint) result.push({ hours: 0, group: "Presenting complaint", text: snapshot.complaint });
  if (snapshot.admission_reasons.length) {
    result.push({ hours: 0, group: "Admission reason", text: snapshot.admission_reasons.join(", ") });
  }
  if (snapshot.comorbidities.length) {
    result.push({ hours: 0, group: "Medical history", text: snapshot.comorbidities.join(", ") });
  }
  const vitalNames: Record<string, string> = { hr: "HR", sbp: "SBP", dbp: "DBP", respiratory_rate: "RR", temperature: "Temp" };
  for (const vital of snapshot.vitals) {
    const text = Object.entries(vital.values)
      .map(([key, value]) => `${vitalNames[key] ?? key} ${value}`).join(" · ");
    result.push({ hours: vital.hours, group: "Vitals", text });
  }
  for (const ecg of snapshot.ecgs) {
    const text = Object.entries(ecg.findings)
      .map(([key, value]) => `${key.replaceAll("_", " ")}: ${value}`).join(" · ");
    result.push({ hours: ecg.hours, group: "ECG", text });
  }
  for (const lab of snapshot.labs) {
    if (lab.collected_hours < lab.resulted_hours) {
      result.push({ hours: lab.collected_hours, group: null, text: `${lab.test_name} · ${pending}` });
    }
    if (lab.status === "resulted") {
      result.push({
        hours: lab.resulted_hours,
        group: /troponin/i.test(lab.test_name) ? "Troponin" : "Laboratory results",
        text: `${lab.test_name}: ${lab.value} ${lab.unit}`,
      });
    }
  }
  for (const order of snapshot.imaging) {
    result.push({ hours: order.hours, group: "Imaging orders", text: order.modality });
  }
  for (const note of entries) {
    result.push({ hours: noteHour(note, snapshot), group: null, text: note.title, note });
  }
  return result.filter((event) => event.hours >= 0 && event.hours <= snapshot.hours + HOUR_EPSILON)
    .sort((a, b) => a.hours - b.hours);
}

export function riskMoments(
  latest: Snapshot,
  trajectory: ModelPrediction[],
  notes: Entry[],
  pending: string,
): RiskMoment[] {
  const primary = trajectory.filter((prediction) => prediction.model === "embedding")
    .sort((a, b) => a.cutoff_hours - b.cutoff_hours);
  const events = observations(latest, notes, pending);
  const threshold = latest.decision?.threshold;
  let nextEvent = 0;

  return primary.map((prediction, index) => {
    const previous = primary[index - 1];
    const change = previous ? prediction.probability - previous.probability : null;
    const significant = previous !== undefined &&
      isSignificantRiskChange(prediction.probability, previous.probability, threshold);

    const groups = new Map<string | null, EvidenceGroup>();
    const driverGroups = new Set([...Object.keys(prediction.group_drivers), ...Object.keys(previous?.group_drivers ?? {})]);
    for (const group of driverGroups) {
      const delta = (prediction.group_drivers[group] ?? 0) - (previous?.group_drivers[group] ?? 0);
      if (Math.abs(delta) >= 0.05) groups.set(group, { group, change: delta, observations: [] });
    }
    if (previous) {
      // The baseline moves with time alone (the calibration is interpolated per grid hour), so any
      // movement at all marks a drift bend — the gate the evidence groups face would hide the very
      // group that explains moments where nothing clinical happened.
      const delta = (prediction.baseline - previous.baseline) * 100;
      if (delta !== 0) groups.set("Model baseline", { group: "Model baseline", change: delta, observations: [] });
    }
    while (nextEvent < events.length && events[nextEvent].hours <= prediction.cutoff_hours + HOUR_EPSILON) {
      const event = events[nextEvent++];
      const existing = groups.get(event.group);
      if (existing) existing.observations.push(event);
      else groups.set(event.group, { group: event.group, change: null, observations: [event] });
    }
    return {
      prediction, previous, change, significant,
      groups: [...groups.values()].sort((a, b) => Math.abs(b.change ?? 0) - Math.abs(a.change ?? 0)),
    };
  });
}

/** Position the marker on the same straight segment the chart draws between scored cutoffs. */
export function traceProbabilityAt(moments: RiskMoment[], hours: number): number {
  const next = moments.findIndex(({ prediction }) => prediction.cutoff_hours >= hours);
  if (next === -1) return moments.at(-1)?.prediction.probability ?? 0;
  const right = moments[next].prediction;
  const left = moments[next - 1]?.prediction;
  if (!left) return right.probability;
  const fraction = (hours - left.cutoff_hours) / (right.cutoff_hours - left.cutoff_hours);
  return left.probability + (right.probability - left.probability) * fraction;
}

