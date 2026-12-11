import type { Snapshot } from "@/lib/types";

export const PATIENT_RECORD_HOURS = 6;

/** The patient's real record, in hours after presentation: from their first recorded timestamp to their last
 *  (vitals, labs collected or resulted, ECGs, imaging). The scored grid runs the full window for everyone, so a
 *  patient with only triage on file would otherwise show hours of nothing; their timeline stops where their data does. */
export function recordSpan(latest: Snapshot | null): { start: number; end: number } {
  if (!latest) return { start: 0, end: PATIENT_RECORD_HOURS };
  const stamps = [
    ...latest.vitals.map((item) => item.hours),
    ...latest.labs.flatMap((lab) => lab.status === "resulted" ? [lab.collected_hours, lab.resulted_hours] : [lab.collected_hours]),
    ...latest.ecgs.map((item) => item.hours),
    ...latest.imaging.map((item) => item.hours),
  ].filter((hours) => Number.isFinite(hours));
  if (stamps.length === 0) return { start: 0, end: 0 };
  const clamp = (hours: number) => Math.min(PATIENT_RECORD_HOURS, Math.max(0, hours));
  return { start: clamp(Math.min(...stamps)), end: clamp(Math.max(...stamps)) };
}

const elapsedUnits = {
  en: { hour: "hour", hours: "hours", minute: "min", minutes: "mins" },
  fr: { hour: "h", hours: "h", minute: "min", minutes: "min" },
  hi: { hour: "घं॰", hours: "घं॰", minute: "मि॰", minutes: "मि॰" },
  pa: { hour: "ਘੰਟਾ", hours: "ਘੰਟੇ", minute: "ਮਿੰਟ", minutes: "ਮਿੰਟ" },
};

export function formatElapsedTime(hours: number, locale: keyof typeof elapsedUnits): string {
  // The record covers the first six hours; anything later reads as "6+ hours".
  if (hours > PATIENT_RECORD_HOURS) return `${PATIENT_RECORD_HOURS}+ ${elapsedUnits[locale].hours}`;
  const totalMinutes = Math.round(hours * 60);
  const wholeHours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  const units = elapsedUnits[locale];

  const hourLabel = wholeHours === 1 ? units.hour : units.hours;
  const minuteLabel = minutes === 1 ? units.minute : units.minutes;
  return `${wholeHours} ${hourLabel} ${String(minutes).padStart(2, "0")} ${minuteLabel}`;
}

/** Compact elapsed label for dense tables and serial values ("4h07").
 * Locale-independent by design: the surrounding labels carry the unit words. */
export function formatElapsedShort(hours: number): string {
  const totalMinutes = Math.round(hours * 60);
  const wholeHours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  return `${wholeHours}h${String(minutes).padStart(2, "0")}`;
}
