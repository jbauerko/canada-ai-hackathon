"use client";

/**
 * Shared formatting helpers for the clinical profile. The design primitives
 * (documents, stamps, labels, disclosures) live in components/chart.tsx —
 * the printed-chart system's shared home.
 */

import { localeTags } from "@/lib/i18n/terms";

/** Cardiologist feedback: signed pp numbers get a tone — red pushes the risk
 * up, blue pulls it down (green kept out of the design system) — so the
 * direction reads without parsing the sign. */
export function pointsTone(value: number): string {
  return value > 0 ? "text-red-700" : value < 0 ? "text-blue-700" : "text-stone-600";
}

/** Format an ISO timestamp for the active UI locale. */
export function formatTimestamp(iso: string, locale: keyof typeof localeTags): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(localeTags[locale], {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** Relative-time steps, coarsest first: [unit, seconds per unit]. */
const RELATIVE_STEPS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

/** Format an ISO timestamp as a short localized relative time ("2 hours
 *  ago", "yesterday") for hover tooltips. */
export function formatRelativeTime(iso: string, locale: keyof typeof localeTags): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const seconds = (date.getTime() - Date.now()) / 1000;
  const rtf = new Intl.RelativeTimeFormat(localeTags[locale], { numeric: "auto" });
  for (const [unit, size] of RELATIVE_STEPS) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit);
  }
  return rtf.format(Math.round(seconds), "second");
}

export function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}
