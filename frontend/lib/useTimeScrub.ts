"use client";

/**
 * State for scrubbing a patient through the first hours after presentation.
 *
 * The slider position is a request; the backend snaps it down to the latest scored cutoff and returns the patient as of
 * that moment (GET /cases/{id}/snapshot), so the data and the predictions always describe the same instant.
 * `picked === null` means "latest" (the end of the window), which is what the page shows before anyone scrubs.
 *
 * Responses are keyed by the (patient, hour) they were fetched for; an answer that arrives after the slider has moved
 * on is ignored, and while a new one is loading the previous moment stays on screen instead of flashing empty.
 * Nothing is set synchronously inside an effect: every state change happens in an event handler, a timer or a promise.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { getPredictions, getSnapshot } from "@/lib/api";
import { BASELINE_MODEL } from "@/lib/baseline";
import type { ModelPrediction, RiskAssessment, Snapshot } from "@/lib/types";

const PLAY_INTERVAL_MS = 450;
const FETCH_DELAY_MS = 60; // lets a fast drag settle before asking the server

export interface TimeScrub {
  /** False until the patient is known to have a time-resolved record; render nothing until true. */
  available: boolean;
  /** Slider position, in hours after presentation. */
  hours: number;
  /** Slider stops (the scored cutoffs), ascending. */
  cutoffs: number[];
  /** The patient at `hours`, or the previous moment while the next one loads. Null only before the first load. */
  snapshot: Snapshot | null;
  /** The patient at the end of the window: where scrubbing starts, and where every event has happened. */
  latest: Snapshot | null;
  /** Every stored prediction (both models, all cutoffs), for the trend chart. */
  trajectory: ModelPrediction[];
  isLatest: boolean;
  loading: boolean;
  failed: boolean;
  playing: boolean;
  setHours: (hours: number) => void;
  goLatest: () => void;
  togglePlay: () => void;
}

interface Base {
  caseId: string;
  latest: Snapshot | null;
  trajectory: ModelPrediction[];
}

interface Outcome {
  key: string;
  snapshot: Snapshot | null;
  failed: boolean;
}

export function useTimeScrub(caseId: string | null): TimeScrub {
  const [base, setBase] = useState<Base | null>(null);
  const [picked, setPicked] = useState<{ caseId: string; hours: number } | null>(null);
  const [outcome, setOutcome] = useState<Outcome>({ key: "", snapshot: null, failed: false });
  const [playing, setPlaying] = useState(false);

  // The end-of-window snapshot and the whole prediction trajectory, once per patient.
  useEffect(() => {
    if (!caseId) return;
    let stale = false;
    Promise.all([getSnapshot(caseId), getPredictions(caseId)])
      .then(([latest, trajectory]) => {
        if (!stale) setBase({ caseId, latest, trajectory });
      })
      .catch(() => {
        if (!stale) setBase({ caseId, latest: null, trajectory: [] });
      });
    return () => {
      stale = true;
    };
  }, [caseId]);

  const ready = base && base.caseId === caseId ? base : null;
  const latest = ready?.latest ?? null;
  const cutoffs = latest?.cutoffs ?? [];
  const end = cutoffs.length ? cutoffs[cutoffs.length - 1] : 0;
  const step = cutoffs.length > 1 ? cutoffs[1] - cutoffs[0] : 0.25;
  const hours = picked && picked.caseId === caseId ? picked.hours : null;
  const key = `${caseId}|${hours}`;

  // The snapshot for a picked hour (nothing to fetch while on "latest").
  useEffect(() => {
    if (!caseId || hours === null || !latest) return;
    let stale = false;
    const timer = setTimeout(() => {
      getSnapshot(caseId, hours)
        .then((snapshot) => {
          if (!stale) setOutcome({ key: `${caseId}|${hours}`, snapshot, failed: snapshot === null });
        })
        .catch(() => {
          if (!stale) setOutcome((previous) => ({ key: `${caseId}|${hours}`, snapshot: previous.snapshot, failed: true }));
        });
    }, FETCH_DELAY_MS);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [caseId, hours, latest]);

  const shown =
    hours === null
      ? latest
      : outcome.snapshot && outcome.snapshot.case_id === caseId
        ? outcome.snapshot
        : latest;
  const current = hours ?? end;

  // Play: advance one stop at a time and stop at the end. The timer reads the live position through a ref.
  const position = useRef(current);
  useEffect(() => {
    position.current = current;
  });
  useEffect(() => {
    if (!playing || !caseId) return;
    const timer = setInterval(() => {
      const next = position.current + step;
      if (next >= end - 1e-9) {
        setPicked({ caseId, hours: end });
        setPlaying(false);
      } else {
        setPicked({ caseId, hours: next });
      }
    }, PLAY_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [playing, caseId, step, end]);

  const setHours = useCallback(
    (value: number) => {
      if (!caseId) return;
      setPlaying(false);
      setPicked({ caseId, hours: value });
    },
    [caseId],
  );
  const goLatest = useCallback(() => {
    setPlaying(false);
    setPicked(null);
  }, []);
  const togglePlay = useCallback(() => {
    if (!caseId) return;
    setPlaying((on) => {
      if (on) return false;
      // pressing play at the end starts over
      if (position.current >= end - 1e-9) setPicked({ caseId, hours: 0 });
      return true;
    });
  }, [caseId, end]);

  return {
    available: latest !== null,
    hours: current,
    cutoffs,
    snapshot: shown,
    latest,
    trajectory: ready?.trajectory ?? [],
    isLatest: hours === null || hours >= end - 1e-9,
    loading: hours !== null && outcome.key !== key && !outcome.failed,
    failed: hours !== null && outcome.key === key && outcome.failed,
    playing,
    setHours,
    goLatest,
    togglePlay,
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
    assessed_at: snapshot.as_of_time,
  }));
}
