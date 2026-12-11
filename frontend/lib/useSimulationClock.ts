"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { getSimulationClock } from "@/lib/api";
import type { SimulationClock } from "@/lib/types";
import { admissionTimes } from "@/lib/occupancy";

export const CLOCK_STEP_MS = 15 * 60 * 1000;
const PLAY_INTERVAL_MS = 550; // per step at 1×; a speed divides it (floor-clamped below)
const MIN_INTERVAL_MS = 40; // fast speeds never go shorter than this per step
/** The offered playback speeds, applied to the play interval; the labels read "0.5×" etc. */
export const PLAY_SPEEDS = [0.5, 1, 2, 4, 8] as const;

export function useSimulationClock() {
  const [bounds, setBounds] = useState<SimulationClock | null>(null);
  const [ready, setReady] = useState(false);
  const [revision, setRevision] = useState(0);
  const [position, setPosition] = useState<number | null>(null);
  const [running, setRunning] = useState(false);
  const [speed, setSpeed] = useState(1);

  useEffect(() => {
    let stale = false;
    getSimulationClock()
      .then((result) => {
        if (!stale) setBounds(result);
      })
      .catch(() => {
        // A refresh failure leaves the previously loaded clock usable.
      })
      .finally(() => {
        if (!stale) setReady(true);
      });
    return () => { stale = true; };
  }, [revision]);

  const admissions = useMemo(() => admissionTimes(bounds?.admissions ?? []), [bounds]);
  const start = bounds?.starts_at ? Date.parse(bounds.starts_at) : null;
  const end = bounds?.ends_at ? Date.parse(bounds.ends_at) : null;
  // The clock opens on the cohort's "now" (the end): the full list shows and a
  // restored patient profile is in range. Scrubbing back unfolds the cohort.
  const asOf = start !== null && end !== null ? Math.min(end, Math.max(start, position ?? end)) : null;
  const playing = running && asOf !== null && end !== null && asOf < end;

  const interval = Math.max(MIN_INTERVAL_MS, PLAY_INTERVAL_MS / speed);

  useEffect(() => {
    if (!playing || asOf === null || end === null) return;
    const next = Math.min(end, asOf + CLOCK_STEP_MS);
    const timer = setTimeout(() => {
      setPosition(next);
      if (next === end) setRunning(false);
    }, interval);
    return () => clearTimeout(timer);
  }, [asOf, end, playing, interval]);

  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  return {
    ready, start, end, asOf, admissions, playing, revision, refresh, speed,
    setSpeed,
    seek: (time: number) => {
      setRunning(false);
      setPosition(time);
    },
    togglePlay: () => {
      if (start === null || end === null || start >= end) return;
      if (!playing && asOf === end) setPosition(start);
      setRunning(!playing);
    },
  };
}
