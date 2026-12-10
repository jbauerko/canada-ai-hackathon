/**
 * Shared UI primitives for the clinical profile page:
 * section card wrapper, entry-type badge, and timestamp formatting.
 */

import type { ReactNode } from "react";
import type { EntryType } from "@/lib/types";

// --- Timestamps ------------------------------------------------------------

export function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-CA", {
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

// --- Entry type badge -------------------------------------------------------

const TYPE_STYLES: Record<EntryType, { label: string; className: string }> = {
  intake: { label: "Intake", className: "bg-teal-100 text-teal-800 border-teal-200" },
  visit: { label: "Visit", className: "bg-sky-100 text-sky-800 border-sky-200" },
  lab: { label: "Lab", className: "bg-violet-100 text-violet-800 border-violet-200" },
  diagnostic: { label: "Diagnostic", className: "bg-amber-100 text-amber-800 border-amber-200" },
};

export function TypeBadge({ type }: { type: EntryType }) {
  const style = TYPE_STYLES[type];
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${style.className}`}
    >
      {style.label}
    </span>
  );
}

// --- Section card -----------------------------------------------------------

export function SectionCard({
  title,
  subtitle,
  action,
  children,
  className = "",
}: {
  title?: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-6 shadow-sm ${className}`}>
      {(title || action) && (
        <header className="mb-4 flex items-start justify-between gap-4">
          <div>
            {title && <h2 className="text-base font-semibold text-slate-900">{title}</h2>}
            {subtitle && <p className="mt-0.5 text-sm text-slate-500">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}
