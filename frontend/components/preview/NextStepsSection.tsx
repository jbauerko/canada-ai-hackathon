"use client";

/**
 * DESIGN MOCK (route /preview) — "Guideline-based next steps" document.
 *
 * Structured guideline suggestions grouped by category, each a ruled card
 * with a priority bar (red = high, amber = moderate, grey = routine — risk
 * marks, not decoration), a tracked-factor stamp, a disclosure toggle
 * revealing the verbatim guideline passage, and a "Reviewed" checkbox
 * (local state only). Pure presentation over canned fixture data — the
 * structured next-steps backend endpoint does not exist yet, which the
 * amber stamp flags.
 *
 * English-only by design; the /preview mock intentionally skips lib/i18n.
 */

import { useState } from "react";
import type { RiskFactor } from "@/lib/types";
import type { NextStep, NextStepCategory, NextStepPriority } from "@/lib/preview-data";
import { ChartSection, SectionLabel, Stamp } from "./chart";

// TODO(i18n): user-facing strings in this file are intentionally English-only
// for design review; the production rebuild wires them into lib/i18n (en/fr/hi/pa).

const CATEGORY_ORDER: ReadonlyArray<{ category: NextStepCategory; heading: string }> = [
  { category: "medication", heading: "Medications" },
  { category: "follow_up", heading: "Follow-up & testing" },
  { category: "lifestyle", heading: "Lifestyle" },
];

// Priority: a risk mark on the card's edge, plus a stamped label.
const PRIORITY_STYLES: Record<NextStepPriority, { bar: string; stamp: string; label: string }> = {
  high: {
    bar: "bg-red-700",
    stamp: "border-red-800/30 bg-red-50 text-red-800",
    label: "High priority",
  },
  moderate: {
    bar: "bg-amber-600",
    stamp: "border-amber-600/40 bg-amber-50 text-amber-800",
    label: "Moderate",
  },
  routine: {
    bar: "bg-stone-300",
    stamp: "border-stone-300 bg-white text-stone-500",
    label: "Routine",
  },
};

/** Copy of `set` with `id` removed when present, added when absent. */
function toggled(set: ReadonlySet<string>, id: string): Set<string> {
  const next = new Set(set);
  if (next.has(id)) {
    next.delete(id);
  } else {
    next.add(id);
  }
  return next;
}

/** One suggestion card (renders as an <li> — always used inside a <ul>). */
function StepCard({
  step,
  factorLabel,
  citationOpen,
  reviewed,
  onToggleCitation,
  onToggleReviewed,
}: {
  step: NextStep;
  factorLabel: string | null;
  citationOpen: boolean;
  reviewed: boolean;
  onToggleCitation: () => void;
  onToggleReviewed: () => void;
}) {
  const priority = PRIORITY_STYLES[step.priority];
  const citation = step.citation;
  return (
    <li
      className={`relative overflow-hidden rounded-md border border-stone-200 bg-white p-4 ${
        reviewed ? "opacity-60" : ""
      }`}
    >
      {/* Priority mark: bar clipped to the card's left edge. */}
      <span aria-hidden="true" className={`absolute inset-y-0 left-0 w-[2px] ${priority.bar}`} />
      <div className="flex items-start gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center rounded-[3px] border px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase tracking-[0.08em] ${priority.stamp}`}
            >
              {priority.label}
            </span>
            {factorLabel !== null && (
              <span className="rounded-[3px] border border-stone-200 bg-stone-50 px-1.5 py-0.5 text-xs font-medium text-stone-600">
                {factorLabel}
              </span>
            )}
          </div>
          <h4 className="mt-2.5 text-sm font-semibold text-stone-900">{step.action}</h4>
          {step.detail !== null && <p className="mt-1 text-sm text-stone-700">{step.detail}</p>}
          <p className="mt-1 text-sm text-stone-500">{step.rationale}</p>

          {citation !== null && (
            <div className="mt-3">
              <button
                type="button"
                onClick={onToggleCitation}
                aria-expanded={citationOpen}
                className="text-xs font-medium text-stone-600 underline decoration-stone-300 underline-offset-2 transition hover:text-stone-900"
              >
                {/* TODO(i18n): English-only toggle label for the design mock. */}
                Guideline citation {citationOpen ? "▾" : "▸"}
              </button>
              {citationOpen && (
                <div className="mt-2">
                  <p className="font-mono text-[11px] text-stone-400">
                    {citation.source} · {citation.section}
                  </p>
                  <blockquote className="mt-1.5 border-l-2 border-red-800 pl-3 text-sm italic text-stone-600">
                    {citation.quote}
                  </blockquote>
                  {/* TODO(i18n): English-only caption for the design mock. */}
                  <p className="mt-1.5 text-xs text-stone-400">Verbatim guideline text</p>
                </div>
              )}
            </div>
          )}
        </div>

        <label className="flex shrink-0 items-center gap-1.5 text-xs font-medium text-stone-500">
          <input
            type="checkbox"
            checked={reviewed}
            onChange={onToggleReviewed}
            className="h-4 w-4 accent-stone-900"
          />
          {/* TODO(i18n): English-only checkbox label for the design mock. */}
          Reviewed
        </label>
      </div>
    </li>
  );
}

export function NextStepsSection({ steps, factors }: { steps: NextStep[]; factors: RiskFactor[] }) {
  const [openCitations, setOpenCitations] = useState<ReadonlySet<string>>(new Set<string>());
  const [reviewedIds, setReviewedIds] = useState<ReadonlySet<string>>(new Set<string>());

  const factorByKey = new Map(factors.map((factor) => [factor.key, factor] as const));

  return (
    <ChartSection
      label="Guideline-based next steps"
      note="Suggested actions for clinician review, grounded in Canadian Cardiovascular Society guidelines."
      action={
        <Stamp tone="amber" title="No backend endpoint returns structured next steps yet; these are canned fixture data">
          Mock data — endpoint to be built
        </Stamp>
      }
    >
      <div className="space-y-6">
        {CATEGORY_ORDER.map(({ category, heading }) => {
          const groupSteps = steps.filter((step) => step.category === category);
          if (groupSteps.length === 0) return null;
          return (
            <div key={category}>
              <SectionLabel>{heading}</SectionLabel>
              <ul className="mt-3 space-y-3">
                {groupSteps.map((step) => (
                  <StepCard
                    key={step.id}
                    step={step}
                    factorLabel={
                      step.factor_key !== null
                        ? factorByKey.get(step.factor_key)?.label ?? null
                        : null
                    }
                    citationOpen={openCitations.has(step.id)}
                    reviewed={reviewedIds.has(step.id)}
                    onToggleCitation={() => setOpenCitations((prev) => toggled(prev, step.id))}
                    onToggleReviewed={() => setReviewedIds((prev) => toggled(prev, step.id))}
                  />
                ))}
              </ul>
            </div>
          );
        })}
      </div>
      <p className="mt-4 border-t border-stone-100 pt-3 text-xs text-stone-400">
        Suggestions are AI-generated from guideline passages and require clinician judgement. This is
        decision support, not a prescription.
      </p>
    </ChartSection>
  );
}
