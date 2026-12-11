"use client";

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { useI18n } from "@/lib/i18n";
import { DRIVER_LABELS, riskMoments, traceProbabilityAt, type RiskMoment } from "@/lib/riskTrend";
import type { Entry } from "@/lib/types";
import type { TimeScrub } from "@/lib/useTimeScrub";
import { MODELS } from "./SnapshotPanel";
import { formatElapsedTime, PATIENT_RECORD_HOURS, recordSpan } from "@/lib/elapsedTime";
import { PatientRecordTicks } from "./PatientTimeSlider";
import { ChartSection } from "./chart";
import { formatPercent, pointsTone } from "./ui";

const PLOT_HEIGHT = "h-[clamp(150px,26dvh,270px)]";
const PERCENT_TICKS = [100, 75, 50, 25, 0];

function formatPoints(value: number): string {
  const magnitude = Math.abs(value);
  // One decimal, widened only while the value would still round to zero: quiet drift bends move the
  // estimate by a few hundredths of a point, and "0.0" would hide exactly the move their marker
  // explains. An exact zero stays "0.0".
  let digits = 1;
  while (magnitude > 0 && digits < 3 && Number(magnitude.toFixed(digits)) === 0) digits++;
  return `${value >= 0 ? "+" : "−"}${magnitude.toFixed(digits)} pp`;
}

const TOLERANCE_HOURS = 0.01; // 36 seconds

/** One dot on the trace. A quiet marker is pure time drift: no event, no significant change. */
type Marker = RiskMoment & { quiet: boolean };

function MomentDetails({ moment, translations, triage }: {
  moment: RiskMoment;
  translations: Record<string, string>;
  triage?: Entry;
}) {
  const { t, locale } = useI18n();
  const { prediction, previous, change, groups, significant } = moment;
  const score = formatPercent(prediction.probability);
  // Only what moved the estimate: groups that changed by a point or more (at most three, largest first), or the single
  // biggest one when nothing moved that much. Smaller shifts add noise, not meaning.
  const ranked = [...groups].filter(({ change }) => change !== null)
    .sort((a, b) => Math.abs(b.change ?? 0) - Math.abs(a.change ?? 0));
  const moved = ranked.filter(({ change }) => Math.abs(change ?? 0) >= 1).slice(0, 3);
  let shown = ranked.length === 0 ? groups.slice(0, 3) : moved.length > 0 ? moved : ranked.slice(0, 1);
  // A moment with no observations anywhere is pure model drift — time passing, not medicine — and the
  // "Model baseline" group is that move's explanation, so it always shows, even when a time-driven
  // feature group moved more.
  const baseline = ranked.find(({ group }) => group === "Model baseline");
  if (baseline && !shown.includes(baseline) && !groups.some(({ observations }) => observations.length > 0)) {
    shown = [...shown.slice(0, 2), baseline];
  }
  return (
    <div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <h3 className="text-sm font-semibold text-stone-900">{t("scrubElapsed")(formatElapsedTime(prediction.cutoff_hours, locale))}</h3>
        <p className="font-mono text-sm text-stone-700">
          {previous && `${formatPercent(previous.probability)} → `}{score}
        </p>
        {change !== null && (
          <p className={`w-full text-xs font-medium ${significant ? "text-blue-800" : "text-stone-600"}`}>
            {t("scrubRiskChange")(formatPoints(change * 100))}
          </p>
        )}
      </div>
      <ul className="mt-2 space-y-1">
        {shown.map(({ group, change, observations }) => (
          <li key={group ?? "context"}>
            <div className="flex items-baseline justify-between gap-3 text-xs">
              <span className="font-semibold text-stone-800">
                {group === null ? t("scrubOtherEvents") : Object.hasOwn(DRIVER_LABELS, group)
                  ? t(DRIVER_LABELS[group as keyof typeof DRIVER_LABELS]) : group}
              </span>
              {change !== null && <span className={`shrink-0 font-mono ${pointsTone(change)}`}>{formatPoints(change)}</span>}
            </div>
            <ul className="text-xs leading-snug text-stone-600">
              {observations.filter((event) => !triage || event.note?.entry_id !== triage.entry_id).slice(0, 1).map((event, index) => (
                <li key={event.note?.entry_id ?? index}>
                  {event.note ? (
                    <details>
                      <summary className="cursor-pointer">{formatElapsedTime(event.hours, locale)} · {event.text}</summary>
                      <p className="mt-1 whitespace-pre-wrap pl-3">
                        {translations[event.note.content] ?? event.note.content}
                      </p>
                    </details>
                  ) : (
                    <span>{formatElapsedTime(event.hours, locale)} · {event.text}</span>
                  )}
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
      {triage && (
        <details key={triage.entry_id} className="mt-2 border-t border-stone-200 pt-2 text-xs text-stone-600">
          <summary className="cursor-pointer font-semibold text-stone-800">{triage.title}</summary>
          <p className="mt-1 whitespace-pre-wrap">
            {translations[triage.content] ?? triage.content}
          </p>
        </details>
      )}
    </div>
  );
}

export function RiskTrend({
  asOf,
  scrub,
  entries,
  translations,
  scrubber,
}: {
  asOf: number | null;
  scrub: TimeScrub;
  entries: Entry[];
  translations: Record<string, string>;
  scrubber?: ReactNode;
}) {
  const { t, locale } = useI18n();
  const [hovered, setHovered] = useState<number | null>(null);
  const [focused, setFocused] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const clipId = useId();
  const detailsId = useId();
  const detailsPanel = useRef<HTMLDivElement>(null);
  const { latest, trajectory } = scrub;
  const sampleCollected = t("scrubSampleCollected");
  const moments = useMemo(
    () => latest ? riskMoments(latest, trajectory, entries, sampleCollected) : [],
    [latest, trajectory, entries, sampleCollected],
  );
  const first = moments[0]?.prediction.cutoff_hours ?? 0;
  const here = scrub.hours;
  // The axis spans exactly the elapsed window — the first scored cutoff through
  // the clock's moment — and the trace rides to its very end: the line's edge
  // connects to a point at the window's edge, so the drawn data always reaches
  // the graph's edge, even between scored cutoffs.
  // It never runs past the patient's last recorded timestamp: a fresh intake has no hours of nothing ahead.
  // Hours are compared with a small tolerance: the record's span is rounded to 4 decimals while a scored cutoff is
  // exact, so without it the newest moment could fall a hair outside the window and lose its dot.
  const recordEnd = recordSpan(latest).end + TOLERANCE_HOURS;
  const windowEnd = asOf !== null && latest
    ? Math.max(first, Math.min(PATIENT_RECORD_HOURS, recordEnd, (asOf - Date.parse(latest.presentation_time)) / 3_600_000))
    : Math.max(first, Math.min(here, recordEnd));
  const visible = moments.filter(({ prediction }) => prediction.cutoff_hours <= windowEnd + TOLERANCE_HOURS);
  // Every bend in the trace gets a dot. The first and the newest moment are always clickable, whatever
  // happened at them; significant changes and moments with attached observations stay primary markers;
  // every other moment whose probability moved at all gets a quiet one. Between scored cutoffs the
  // estimate still drifts with time (the calibration is interpolated per grid hour and features encode
  // elapsed time), so without quiet markers those kinks had nothing clickable to explain them.
  const markers = visible.flatMap((moment, index): Marker[] => {
    if (index === 0 || index === visible.length - 1 || moment.significant
      || moment.groups.some((group) => group.observations.length > 0)) {
      return [{ ...moment, quiet: false }];
    }
    return moment.change ? [{ ...moment, quiet: true }] : [];
  });
  const preview = markers.find(({ prediction }) => prediction.cutoff_hours === (hovered ?? focused));
  const pinned = markers.find(({ prediction }) => prediction.cutoff_hours === selected);
  const highlighted = preview ?? pinned ?? markers.findLast(({ significant }) => significant);
  const details = highlighted ?? markers.at(-1);
  const latestTriage = useMemo(() => {
    if (!latest) return undefined;
    const cutoff = asOf ?? Date.parse(latest.as_of_time);
    let triage: Entry | undefined;
    let triageTime = -Infinity;
    for (const entry of entries) {
      if (!entry.recorded_at && entry.type !== "intake") continue;
      const time = Date.parse(entry.recorded_at ?? entry.created_at);
      if (time > cutoff || !(time >= triageTime)) continue;
      triage = entry;
      triageTime = time;
    }
    return triage;
  }, [asOf, entries, latest]);
  const detailsHour = details?.prediction.cutoff_hours;
  useEffect(() => {
    if (detailsPanel.current) detailsPanel.current.scrollTop = 0;
  }, [detailsHour]);

  const series = useMemo(() => MODELS.map((model) => ({
    ...model,
    points: trajectory.filter((p) => p.model === model.id).sort((a, b) => a.cutoff_hours - b.cutoff_hours),
  })).filter((line) => line.points.length > 0), [trajectory]);
  if (!details) return scrubber ?? null;

  const narrowShown = scrub.frames.some((frame) =>
    frame.hours <= windowEnd && frame.disagreement && frame.disagreement.kind !== "none",
  );
  const shownSeries = series.filter((line) => line.id !== "embedding-narrow" || narrowShown);
  // The scrubber below keeps the fixed 0–6h frame of the whole record.
  const windowSize = windowEnd - first;
  const x = (hour: number) => (windowSize > 0 ? ((hour - first) / windowSize) * 100 : 0);
  const traceLeft = x(windowEnd);
  const cursorLeft = asOf !== null && latest ? traceLeft : null;
  const probability = traceProbabilityAt(moments, windowEnd);
  const bottom = (value: number) => value * 100;

  return (
    <ChartSection label={t("scrubTrend")}>
      <div className="grid items-start gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(210px,29%)]">
        <div className="flex min-w-0 flex-col pl-10 pr-4">
          <div className={`relative mt-2 ${PLOT_HEIGHT}`}>
            {PERCENT_TICKS.map((tick) => (
              <div key={tick} className="absolute inset-x-0 border-t border-stone-200" style={{ bottom: `${tick}%` }}>
                <span className="absolute right-full mr-2 -translate-y-1/2 font-mono text-[10px] text-stone-600">{tick}%</span>
              </div>
            ))}
            <svg
              aria-hidden="true"
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              className="pointer-events-none absolute inset-0 h-full w-full overflow-visible"
            >
              <defs>
                <clipPath id={clipId}>
                  <rect x="-1" y="-2" width={traceLeft + 1} height="104" />
                </clipPath>
              </defs>
              <g clipPath={`url(#${clipId})`}>
                {shownSeries.map((line) => (
                  <polyline
                    key={line.id}
                    points={line.points.map((p) => `${x(p.cutoff_hours)},${100 - bottom(p.probability)}`).join(" ")}
                    fill="none"
                    stroke={line.color}
                    strokeWidth={line.dash ? 2 : 3}
                    strokeDasharray={line.dash}
                    strokeLinejoin="round"
                    vectorEffect="non-scaling-stroke"
                  />
                ))}
              </g>
            </svg>
            {cursorLeft !== null && (
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-y-0 w-px bg-stone-500"
                style={{ left: `${cursorLeft}%` }}
              />
            )}
            <span
              aria-hidden="true"
              className="pointer-events-none absolute z-10 size-3 -translate-x-1/2 translate-y-1/2 rounded-full border-2 border-white bg-stone-900 ring-1 ring-stone-600"
              style={{ left: `${traceLeft}%`, bottom: `${bottom(probability)}%` }}
            />
            {markers.map(({ prediction, significant, quiet }) => {
              const hour = prediction.cutoff_hours;
              const showingDetails = details.prediction.cutoff_hours === hour;
              return (
                <button
                  key={hour}
                  type="button"
                  aria-label={`${t("scrubElapsed")(formatElapsedTime(hour, locale))} · ${formatPercent(prediction.probability)}`}
                  aria-controls={detailsId}
                  aria-pressed={pinned?.prediction.cutoff_hours === hour}
                  aria-current={showingDetails ? "time" : undefined}
                  onPointerEnter={() => setHovered(hour)}
                  onPointerLeave={() => setHovered(null)}
                  onFocus={() => setFocused(hour)}
                  onBlur={() => setFocused(null)}
                  onClick={() => setSelected((current) => (current === hour ? null : hour))}
                  className="group absolute z-20 grid size-6 -translate-x-1/2 translate-y-1/2 cursor-pointer place-items-center rounded-full focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-stone-900"
                  style={{ left: `${x(hour)}%`, bottom: `${bottom(prediction.probability)}%` }}
                >
                  {/* Filled ink dots for events and the window's anchors; significant changes in blue;
                      quiet drift bends as hollow dots, so real events still stand out. */}
                  <span className={`rounded-full border shadow-sm transition-[transform,box-shadow] group-hover:scale-125 motion-reduce:transition-none ${
                    significant ? "size-3 border-white bg-blue-700"
                      : quiet ? "size-2 border-stone-600 bg-white"
                        : "size-2 border-white bg-stone-700"} ${showingDetails ? "ring-2 ring-stone-600 ring-offset-2 ring-offset-white" : ""}`} />
                  {/* The probability rides only the marked changes — one label
                      per bend would crowd the trace; the other dots still tell
                      their score in the details panel. */}
                  {significant && (
                    <span
                      aria-hidden="true"
                      className="pointer-events-none absolute bottom-full left-1/2 z-30 mb-1.5 -translate-x-1/2 whitespace-nowrap rounded border border-stone-300 bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold text-stone-800 shadow-sm transition-transform duration-150 group-hover:-translate-y-0.5 motion-reduce:transition-none"
                    >
                      {formatPercent(prediction.probability)}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          {/* The plot's own hour labels, on the rescaled axis; the scrubber below
              is a separate control with its own fixed 0–6h scale. */}
          <div className="mt-1">
            <PatientRecordTicks from={first} to={windowEnd} />
          </div>
          {scrubber && <div className="mt-1.5">{scrubber}</div>}
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-stone-600">
            {shownSeries.map((line) => (
              <span key={line.id} className="inline-flex items-center gap-1.5">
                <span aria-hidden="true" className={`w-4 border-t-2 ${line.dash ? "border-dashed" : ""}`} style={{ borderColor: line.color }} />
                {t(line.label)}
              </span>
            ))}
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden="true" className="size-2 rounded-full bg-blue-700" />
              {t("scrubMarkedChange")}
            </span>
          </div>
        </div>
        <div ref={detailsPanel} id={detailsId}
          className="max-h-44 min-w-0 overflow-y-auto rounded border border-stone-200 bg-stone-50 p-3 lg:h-[clamp(150px,26dvh,270px)] lg:max-h-none"
          aria-label={t("scrubChangeDetails")} role="region">
          <MomentDetails moment={details} translations={translations} triage={highlighted ? undefined : latestTriage} />
        </div>
      </div>
    </ChartSection>
  );
}
