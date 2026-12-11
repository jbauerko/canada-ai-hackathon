export const PATIENT_RECORD_HOURS = 6;

const elapsedUnits = {
  en: { hour: "hour", hours: "hours", minute: "min", minutes: "mins" },
  fr: { hour: "h", hours: "h", minute: "min", minutes: "min" },
  hi: { hour: "घं॰", hours: "घं॰", minute: "मि॰", minutes: "मि॰" },
  pa: { hour: "ਘੰਟਾ", hours: "ਘੰਟੇ", minute: "ਮਿੰਟ", minutes: "ਮਿੰਟ" },
};

export function formatElapsedTime(hours: number, locale: keyof typeof elapsedUnits): string {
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
