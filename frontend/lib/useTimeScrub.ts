"use client";

import { useEffect, useMemo, useState } from "react";
import { getSimulation } from "@/lib/api";
import { BASELINE_MODEL } from "@/lib/baseline";
import type { ModelPrediction, RiskAssessment, Snapshot } from "@/lib/types";

const NO_FRAMES: Snapshot[] = [];

export interface TimeScrub {
  available: boolean;
  hours: number;
  cutoffs: number[];
  snapshot: Snapshot | null;
  latest: Snapshot | null;
  frames: Snapshot[];
  trajectory: ModelPrediction[];
  loading: boolean;
  failed: boolean;
  /** The clock is earlier than the patient's first scored moment: not triaged yet, so nothing may be shown. */
  beforeTriage: boolean;
  /** The clock is past the patient's last scored cutoff: the shown moment is the last one there is. */
  pastLastCutoff: boolean;
}

interface LoadedSimulation {
  caseId: string;
  key: string;
  frames: Snapshot[];
  failed: boolean;
}

export function useTimeScrub(caseId: string | null, revision: string | null, asOf: number | null): TimeScrub {
  const key = JSON.stringify([caseId, revision]);
  const [loaded, setLoaded] = useState<LoadedSimulation | null>(null);

  useEffect(() => {
    if (!caseId) return;
    const controller = new AbortController();
    getSimulation(caseId, controller.signal)
      .then((frames) => {
        if (!controller.signal.aborted) setLoaded({ caseId, key, frames, failed: false });
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoaded((previous) => ({
          caseId, key, frames: previous?.caseId === caseId ? previous.frames : [], failed: true,
        }));
      });
    return () => controller.abort();
  }, [caseId, key]);

  const ready = loaded?.caseId === caseId ? loaded : null;
  const frames = ready?.frames ?? NO_FRAMES;
  const trajectory = useMemo(() => frames.flatMap((frame) =>
    frame.predictions.filter((prediction) => Math.abs(prediction.cutoff_hours - frame.hours) < 1e-9)
  ), [frames]);
  const latest = frames.at(-1) ?? null;
  const snapshot = asOf === null ? latest : frames.findLast((frame) => Date.parse(frame.as_of_time) <= asOf) ?? null;
  const firstAt = frames.length > 0 ? Date.parse(frames[0].as_of_time) : null;
  const lastAt = latest ? Date.parse(latest.presentation_time) + (latest.cutoffs.at(-1) ?? 0) * 3_600_000 : null;

  return {
    available: snapshot !== null,
    hours: snapshot ? Math.min(snapshot.hours, snapshot.cutoffs.at(-1) ?? snapshot.hours) : 0,
    cutoffs: latest?.cutoffs ?? [],
    snapshot,
    latest,
    frames,
    trajectory,
    loading: caseId !== null && ready?.key !== key,
    failed: ready?.key === key && ready.failed,
    beforeTriage: asOf !== null && firstAt !== null && asOf < firstAt,
    pastLastCutoff: asOf !== null && lastAt !== null && asOf > lastAt,
  };
}

/**
 * The page's RiskAssessments rebuilt from each model's stored prediction at a moment, so the existing risk panels can
 * follow the slider. Group contributions are in percentage points, exactly as the backend's own assessments carry them.
 */
export function risksAt(snapshot: Snapshot): RiskAssessment[] {
  return snapshot.predictions
    .filter((prediction) => prediction.model !== BASELINE_MODEL) // the baseline is a footnote, not a panel
    .map((prediction) => ({
    score: prediction.probability,
    ci_lower: null,
    ci_upper: null,
    drivers: Object.entries(prediction.group_drivers).map(([feature, contribution]) => ({
      feature,
      contribution,
      value: null,
    })),
    driver_unit: "probability_points",
    imputed_fields: [],
    model: prediction.model,
    assessed_at: new Date(Date.parse(snapshot.presentation_time) + prediction.cutoff_hours * 3_600_000).toISOString(),
  }));
}
