"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n";
import { PLAY_SPEEDS, type useSimulationClock } from "@/lib/useSimulationClock";
import { formatTimestamp } from "./ui";
import { EMPTY_OCCUPANCY_COLOR, getOccupancy, occupancyColor } from "@/lib/occupancy";

const MINUTE_MS = 60_000;
const HOUR_MS = 3_600_000;

export function TimeSlider({ clock }: { clock: ReturnType<typeof useSimulationClock> }) {
  const { locale, t } = useI18n();
  const track = useRef<HTMLDivElement>(null);
  const [dragging, setDragging] = useState(false);
  const { segments, peak } = useMemo(() => getOccupancy(clock.admissions), [clock.admissions]);
  // Transitions start one frame after mount, so nothing animates from left: 0.
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    const frame = requestAnimationFrame(() => setMounted(true));
    return () => cancelAnimationFrame(frame);
  }, []);

  const { start, end, asOf } = clock;
  const trackPaths = useMemo(() => {
    const paths = new Map<number, string>();
    if (start === null || end === null || start >= end) return paths;
    for (const segment of segments) {
      const left = 1000 * (segment.start - start) / (end - start);
      const right = 1000 * (segment.end - start) / (end - start);
      const rect = `M${left} 0H${right}V10H${left}Z`;
      paths.set(segment.count, (paths.get(segment.count) ?? "") + rect);
    }
    return paths;
  }, [end, segments, start]);
  if (start === null || end === null || asOf === null) return null;
  const span = end - start;
  const empty = span <= 0;
  const fraction = empty ? 0 : (asOf - start) / span;
  const timestamp = formatTimestamp(new Date(asOf).toISOString(), locale);
  const admitted = segments.find((segment) => segment.start <= asOf && asOf < segment.end)?.count ?? 0;
  const admittedLabel = t("clockPatientsAdmitted")(admitted);

  const roundMinute = (time: number) =>
    Math.min(end, Math.max(start, Math.round(time / MINUTE_MS) * MINUTE_MS));
  const seekFraction = (at: number) => {
    if (!empty) clock.seek(roundMinute(start + Math.min(1, Math.max(0, at)) * span));
  };
  const fractionFromPointer = (clientX: number) => {
    const rect = track.current?.getBoundingClientRect();
    if (!rect || rect.width === 0) return null;
    return Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
  };
  const nudge = (minutes: number) => {
    if (!empty) clock.seek(roundMinute(asOf + minutes * MINUTE_MS));
  };

  const ticks: number[] = [];
  const tickStep = HOUR_MS * Math.max(1, Math.ceil(span / (24 * HOUR_MS)));
  for (let time = Math.ceil((start + 1) / tickStep) * tickStep; time < end; time += tickStep) {
    ticks.push(time);
  }

  const legend = Array.from(new Set([0, 1, Math.round(1 + (peak - 1) * 0.5), Math.round(1 + (peak - 1) * 0.75), peak]))
    .filter((count) => count <= peak)
    .sort((a, b) => a - b);

  return (
    <div className="flex flex-col gap-1.5 motion-safe:animate-timeline-in">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">
          {t("cohortClock")}
        </p>
        <time dateTime={new Date(asOf).toISOString()} className="font-mono text-sm font-semibold text-stone-900">
          {timestamp}
        </time>
      </div>
      <div
        ref={track}
        role="slider"
        aria-label={t("cohortClock")}
        aria-valuemin={start}
        aria-valuemax={end}
        aria-valuenow={asOf}
        aria-valuetext={`${timestamp} · ${admittedLabel}`}
        aria-disabled={empty || undefined}
        tabIndex={empty ? -1 : 0}
        onPointerDown={(event) => {
          if (empty || !event.isPrimary || event.button !== 0) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          setDragging(true);
          const at = fractionFromPointer(event.clientX);
          if (at !== null) seekFraction(at);
        }}
        onPointerMove={(event) => {
          if (!dragging) return;
          const at = fractionFromPointer(event.clientX);
          if (at !== null) seekFraction(at);
        }}
        onPointerUp={() => setDragging(false)}
        onPointerCancel={() => setDragging(false)}
        onLostPointerCapture={() => setDragging(false)}
        onKeyDown={(event) => {
          switch (event.key) {
            case "ArrowLeft":
              nudge(-1);
              break;
            case "ArrowRight":
              nudge(1);
              break;
            case "Home":
              if (!empty) clock.seek(start);
              break;
            case "End":
              if (!empty) clock.seek(end);
              break;
            default:
              return;
          }
          event.preventDefault();
        }}
        className="relative h-5 w-full cursor-pointer touch-none select-none focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-stone-900 aria-disabled:cursor-default"
      >
        <svg
          aria-hidden="true"
          viewBox="0 0 1000 10"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-x-0 top-1/2 h-2.5 w-full -translate-y-1/2"
        >
          <rect width="1000" height="10" fill={EMPTY_OCCUPANCY_COLOR} />
          {[...trackPaths].map(([count, path]) => (
            <path key={count} d={path} fill={occupancyColor(count, peak)} />
          ))}
        </svg>
        {ticks.map((time) => (
          <span
            key={time}
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 h-4 w-px -translate-x-1/2 -translate-y-1/2 bg-stone-800/40"
            style={{ left: `${((time - start) / span) * 100}%` }}
          />
        ))}
        {/* The thumb: glued to the pointer while dragging, gliding to every
            programmatic change otherwise. */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute top-1/2 size-4 -translate-x-1/2 -translate-y-1/2 rounded-full border border-stone-300 bg-stone-900 shadow-sm"
          style={{ left: `${fraction * 100}%`, transition: mounted && !dragging ? "left 160ms ease-out" : "none" }}
        />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[11px] text-stone-600">
        <span>{admittedLabel}</span>
        <div role="group" aria-label={t("clockOccupancyLegend")} className="flex flex-wrap gap-x-2">
          {legend.map((count) => (
            <span key={count} className="inline-flex items-center gap-1">
              <span aria-hidden="true" className="size-2 rounded-sm" style={{ backgroundColor: occupancyColor(count, peak) }} />
              {count > 0 && count === peak ? t("clockOccupancyPeak")(count) : count}
            </span>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={clock.togglePlay}
            disabled={empty}
            className="rounded-[4px] border border-stone-300 px-3 py-1.5 text-xs font-semibold text-stone-700 transition hover:bg-stone-100 disabled:opacity-40"
          >
            {clock.playing ? `❚❚ ${t("scrubPause")}` : `▶ ${t("scrubPlay")}`}
          </button>
          {/* Playback speed: divides the play interval; the × labels are locale-neutral. */}
          <label className="flex items-center gap-1">
            <span className="sr-only">{t("playbackSpeed")}</span>
            <select
              value={clock.speed}
              onChange={(event) => clock.setSpeed(Number(event.target.value))}
              className="rounded-[4px] border border-stone-300 bg-white px-1.5 py-1.5 text-xs font-medium text-stone-700 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
            >
              {PLAY_SPEEDS.map((value) => (
                <option key={value} value={value}>
                  {value}×
                </option>
              ))}
            </select>
          </label>
        </div>
        <button
          type="button"
          onClick={() => clock.seek(end)}
          disabled={asOf === end}
          className="rounded-[4px] border border-stone-300 px-3 py-1.5 text-xs font-medium text-stone-700 transition hover:bg-stone-100 disabled:cursor-default disabled:opacity-40"
        >
          {t("scrubNow")}
        </button>
      </div>
    </div>
  );
}
