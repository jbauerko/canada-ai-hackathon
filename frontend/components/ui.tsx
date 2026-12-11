"use client";

/**
 * Shared formatting helpers for the clinical profile. The design primitives
 * (documents, stamps, labels, disclosures) live in components/chart.tsx —
 * the printed-chart system's shared home.
 */

import { localeTags } from "@/lib/i18n/terms";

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

export function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}
