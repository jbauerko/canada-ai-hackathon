"use client";

import { formatElapsedTime, PATIENT_RECORD_HOURS } from "@/lib/elapsedTime";
import { useI18n } from "@/lib/i18n";

const MINUTE_MS = 60_000;
const RECORD_MINUTES = PATIENT_RECORD_HOURS * 60;

/** Hour labels along the record axis, stretched over `from`..`to` hours: the
 *  plot's rescaled window. Half-hour marks appear while the window is short. */
export function PatientRecordTicks({
  from = 0,
  to = PATIENT_RECORD_HOURS,
}: {
  from?: number;
  to?: number;
}) {
  const span = to - from;
  const step = span <= 2 ? 0.5 : 1;
  const ticks: number[] = [];
  if (span > 0) {
    for (let index = Math.ceil(from / step - 1e-9); index * step <= to + 1e-9; index += 1) {
      ticks.push(index * step);
    }
  }
  return (
    <div aria-hidden="true" className="relative h-3 font-mono text-[10px] leading-none text-stone-600">
      {ticks.map((at) => (
        <span
          key={at}
          className="absolute -translate-x-1/2"
          style={{ left: `${((at - from) / span) * 100}%` }}
        >
          {at % 1 === 0 ? `${at}h` : `${at * 60}m`}
        </span>
      ))}
    </div>
  );
}

export function PatientTimeSlider({
  startsAt,
  asOf,
  onSeek,
}: {
  startsAt: number;
  asOf: number;
  onSeek: (timestamp: number) => void;
}) {
  const { locale, t } = useI18n();
  const minutes = Math.min(RECORD_MINUTES, Math.max(0, (asOf - startsAt) / MINUTE_MS));
  const elapsedWidth = `${(minutes / RECORD_MINUTES) * 100}%`;

  return (
    <div className="shrink-0">
      <div className="relative">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 top-1/2 h-[3px] -translate-y-1/2 overflow-hidden rounded-sm bg-stone-300"
        >
          <div className="h-full bg-stone-700" style={{ width: elapsedWidth }} />
        </div>
        <input
          aria-label={t("scrubSliderLabel")}
          type="range"
          min={0}
          max={RECORD_MINUTES}
          step={1}
          value={minutes}
          aria-valuetext={t("scrubElapsed")(formatElapsedTime(minutes / 60, locale))}
          onChange={(event) => onSeek(startsAt + event.currentTarget.valueAsNumber * MINUTE_MS)}
          className="patient-record-scrubber relative block h-5 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-stone-900"
        />
      </div>
      <PatientRecordTicks />
    </div>
  );
}
