"use client";

/**
 * The time slider: a bar pinned to the bottom of the window (it sticks while the page scrolls and rests at the end of
 * the page). Scrubbing, or pressing play, asks the server for the patient as of that hour; the bar also reads out both
 * models' probability for the moment so the effect is visible without scrolling back up.
 *
 * A floating overlay, not a document — so like the add-entry dialog it keeps
 * its shadow; everything else follows the printed-chart tokens (components/chart.tsx).
 */

import type { TimeScrub } from "@/lib/useTimeScrub";
import { useI18n } from "@/lib/i18n";
import { MODELS, formatHour } from "./SnapshotPanel";
import { formatPercent, formatTimestamp } from "./ui";

export function TimeSlider({ scrub }: { scrub: TimeScrub }) {
  const { locale, t } = useI18n();
  const { snapshot, cutoffs } = scrub;
  if (!scrub.available || cutoffs.length < 2) return null;
  const min = cutoffs[0];
  const max = cutoffs[cutoffs.length - 1];
  const step = cutoffs[1] - cutoffs[0];
  const ticks = Array.from({ length: Math.floor(max) + 1 }, (_, h) => h);
  return (
    <div className="sticky bottom-3 z-30 rounded-md border border-stone-200 bg-white/95 p-4 shadow-lg backdrop-blur">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <button
          type="button"
          onClick={scrub.togglePlay}
          className="rounded-[4px] border border-stone-300 px-3 py-1.5 text-xs font-semibold text-stone-700 transition hover:bg-stone-100"
        >
          {scrub.playing ? `❚❚ ${t("scrubPause")}` : `▶ ${t("scrubPlay")}`}
        </button>
        <div className="min-w-0 flex-1 basis-64">
          <input
            type="range"
            min={min}
            max={max}
            step={step}
            value={scrub.hours}
            onChange={(event) => scrub.setHours(Number(event.target.value))}
            aria-label={t("scrubSliderLabel")}
            aria-valuetext={t("scrubHour")(formatHour(scrub.hours))}
            className="block w-full accent-stone-900"
          />
          <div className="relative mt-1 h-4 text-[11px] text-stone-400" aria-hidden="true">
            {ticks.map((h) => (
              <span
                key={h}
                className="absolute -translate-x-1/2"
                style={{ left: `${((h - min) / (max - min)) * 100}%` }}
              >
                {h}h
              </span>
            ))}
          </div>
        </div>
        <div className="text-right">
          <p className="font-mono text-sm font-semibold text-stone-900">{t("scrubHour")(formatHour(scrub.hours))}</p>
          {snapshot && (
            <p className="text-[11px] text-stone-500">{formatTimestamp(snapshot.as_of_time, locale)}</p>
          )}
        </div>
        <button
          type="button"
          onClick={scrub.goLatest}
          disabled={scrub.isLatest}
          className="rounded-[4px] border border-stone-300 px-3 py-1.5 text-xs font-medium text-stone-700 transition hover:bg-stone-100 disabled:cursor-default disabled:opacity-40"
        >
          {t("scrubNow")}
        </button>
      </div>
      {snapshot && (
        <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-stone-600">
          {MODELS.map((model) => {
            const p = snapshot.predictions.find((x) => x.model === model.id);
            return p ? (
              <span key={model.id} className="inline-flex items-center gap-1.5">
                <span className="inline-block h-2 w-2 rounded-full" style={{ background: model.color }} />
                {t(model.label)}
                <span className="font-mono font-semibold text-stone-900">{formatPercent(p.probability)}</span>
              </span>
            ) : null;
          })}
        </p>
      )}
    </div>
  );
}
