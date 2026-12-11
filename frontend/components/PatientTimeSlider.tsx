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
  const ticks: number[] = span > 0 ? [] : [from];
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
          style={{ left: span > 0 ? `${((at - from) / span) * 100}%` : "0%" }}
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
  startHours = 0,
  endHours = PATIENT_RECORD_HOURS,
  onSeek,
}: {
  startsAt: number;
  asOf: number;
  /** The patient's first and last recorded moments (hours after presentation). A patient with nothing past
   *  triage has nowhere to scrub to, so the slider spans only their record, not the full six hours. */
  startHours?: number;
  endHours?: number;
  onSeek: (timestamp: number) => void;
}) {
  const { locale, t } = useI18n();
  const beginMs = startsAt + startHours * 60 * MINUTE_MS;
  const endMinutes = Math.round(Math.min(RECORD_MINUTES, Math.max(startHours, endHours)) * 60 - startHours * 60);
  const minutes = Math.min(endMinutes, Math.max(0, (asOf - beginMs) / MINUTE_MS));
  const elapsedWidth = endMinutes > 0 ? `${(minutes / endMinutes) * 100}%` : "100%";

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
          max={endMinutes}
          disabled={endMinutes === 0}
          step={1}
          value={minutes}
          aria-valuetext={t("scrubElapsed")(formatElapsedTime(startHours + minutes / 60, locale))}
          onChange={(event) => onSeek(beginMs + event.currentTarget.valueAsNumber * MINUTE_MS)}
          className="patient-record-scrubber relative block h-5 cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-stone-900"
        />
      </div>
      <PatientRecordTicks from={startHours} to={startHours + endMinutes / 60} />
    </div>
  );
}
