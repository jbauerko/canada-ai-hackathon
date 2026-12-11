"use client";

/**
 * Design primitives for the "printed chart" direction (see
 * frontend/DESIGN.md) — the app's shared design system. The /preview mocks
 * prototyped these; the live pages (app/page.tsx and its components)
 * adopted them at design sign-off. If a live component needs a card,
 * label, stamp, disclosure or the rhythm strip, it comes from here.
 *
 * Verbs: warm paper, white documents with hairline rules (no shadows),
 * ink chrome, chart-stamp section labels, and ECG blue reserved for risk
 * marks (score, trace, high-priority, abnormal flags) — never chrome.
 */

import type { CSSProperties, ReactNode } from "react";

// --- Tokens (DESIGN.md) ------------------------------------------------------

export const PAPER = "#FBFAF7";
export const INK = "#1C1917";
export const ECG_BLUE = "#1D4ED8";

/** IBM Plex Sans, set on the /preview page container. */
export const sansFont: CSSProperties = { fontFamily: "var(--plex-sans), system-ui, sans-serif" };

// --- Section label (chart-stamp language) -------------------------------------

/** Small-caps tracked label used for section and group headings. */
export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <h3 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">
      {children}
    </h3>
  );
}

// --- Document section ----------------------------------------------------------

/**
 * A "document": white surface, hairline border, no shadow, no rules inside —
 * the label row floats on the content (density over decoration; the frame
 * is the only line a document needs).
 */
export function ChartSection({
  label,
  note,
  noteClassName = "",
  action,
  children,
  className = "",
}: {
  /** Optional: with no label, note or action there is no header row at all. */
  label?: string;
  note?: string;
  /** Extra classes for the note, e.g. responsive hiding on narrow boards. */
  noteClassName?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`flex flex-col rounded-md border border-stone-200 bg-white ${className}`}>
      {(label || note || action) && (
        <header className="flex shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-5 py-3">
          <div className="flex items-baseline gap-3">
            {label && <SectionLabel>{label}</SectionLabel>}
            {note && <p className={`text-xs text-stone-400 ${noteClassName}`}>{note}</p>}
          </div>
          {action}
        </header>
      )}
      {/* flex-1 with internal scroll: when the section is height-bounded
          (h-full), the header stays pinned and only the content scrolls. */}
      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
    </section>
  );
}

// --- Stamp (badge) --------------------------------------------------------------

export type StampTone = "ink" | "amber" | "blue";

const STAMP_TONES: Record<StampTone, string> = {
  ink: "border-stone-300 bg-white text-stone-600",
  amber: "border-amber-600/40 bg-amber-50 text-amber-800",
  blue: "border-blue-800/30 bg-blue-50 text-blue-800",
};

/** Squared small-caps mono tag for types, statuses and badges. */
export function Stamp({
  tone = "ink",
  children,
  title,
}: {
  tone?: StampTone;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center rounded-[3px] border px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.08em] ${STAMP_TONES[tone]}`}
    >
      {children}
    </span>
  );
}

// --- Disclosure (progressive explanation) ---------------------------------------

/**
 * A collapsed explanation row: no rules — spacing, weight and the chevron
 * carry the affordance. Native <details> — explainability is discoverable
 * on click, not thrown at the reader (DESIGN.md: density over decoration).
 */
export function Disclosure({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 py-2.5 text-left text-sm font-semibold text-stone-800 [&::-webkit-details-marker]:hidden">
        {summary}
        <span
          className="shrink-0 text-xs text-stone-400 transition-transform group-open:rotate-90"
          aria-hidden="true"
        >
          ▸
        </span>
      </summary>
      <div className="pb-3">{children}</div>
    </details>
  );
}

// --- ECG rhythm strip (the signature detail) ------------------------------------

/** One cardiac complex (P-QRS-T) drawn across a 120px unit at y-baseline 36. */
const BEAT_WIDTH = 120;
const COMPLEX = [
  [28, 36],
  [34, 30],
  [40, 36],
  [50, 36],
  [54, 50], // Q dip
  [58, 8], // R spike
  [62, 54], // S dip
  [66, 36],
  [84, 26], // T wave
  [96, 36],
];

function tracePoints(beats: number): string {
  const points: string[] = [];
  const width = BEAT_WIDTH * beats;
  points.push(`0,36`);
  for (let beat = 0; beat < beats; beat += 1) {
    for (const [dx, y] of COMPLEX) {
      points.push(`${beat * BEAT_WIDTH + dx},${y}`);
    }
    points.push(`${beat * BEAT_WIDTH + BEAT_WIDTH},36`);
  }
  points.push(`${width},36`);
  return points.join(" ");
}

/**
 * ECG rhythm strip: blue trace over a faint blue grid, like the paper strip
 * from a chart. Decorative (aria-hidden); flat, no animation.
 */
export function EcgStrip({ beats = 4, className = "" }: { beats?: number; className?: string }) {
  const width = BEAT_WIDTH * beats;
  return (
    <svg
      viewBox={`0 0 ${width} 64`}
      preserveAspectRatio="none"
      aria-hidden="true"
      className={`block h-16 w-full rounded-[4px] border border-stone-200 bg-white ${className}`}
    >
      <defs>
        {/* ECG-paper grid: 6px minor, 30px major, both faint blue */}
        <pattern id="ecg-minor" width="6" height="6" patternUnits="userSpaceOnUse">
          <path d="M6 0H0V6" fill="none" stroke={ECG_BLUE} strokeWidth="0.5" opacity="0.08" />
        </pattern>
        <pattern id="ecg-major" width="30" height="30" patternUnits="userSpaceOnUse">
          <path d="M30 0H0V30" fill="none" stroke={ECG_BLUE} strokeWidth="0.75" opacity="0.12" />
        </pattern>
      </defs>
      <rect width={width} height="64" fill="url(#ecg-minor)" />
      <rect width={width} height="64" fill="url(#ecg-major)" />
      <polyline
        points={tracePoints(beats)}
        fill="none"
        stroke={ECG_BLUE}
        strokeWidth="1.5"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  );
}
