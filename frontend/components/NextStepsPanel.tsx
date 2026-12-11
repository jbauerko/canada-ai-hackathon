"use client";

/** Guideline-based next steps: structured suggestions for the clinician, each
 *  grounded in a machine-validated verbatim guideline citation, with a
 *  "reviewed" checkbox so nothing slips past the clinician (local state). */

import { useState } from "react";
import { getNextSteps } from "@/lib/api";
import type { NextStep, NextStepCategory, NextSteps, NextStepPriority } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { useTranslatedTexts } from "@/lib/i18n/translations";
import { useRequestedContext } from "@/lib/useRequestedContext";
import { ChartSection, SectionLabel, Stamp } from "./chart";

const CATEGORY_ORDER: ReadonlyArray<{
  category: NextStepCategory;
  key: "nextStepsCategoryMedication" | "nextStepsCategoryFollowUp" | "nextStepsCategoryLifestyle";
}> = [
  { category: "medication", key: "nextStepsCategoryMedication" },
  { category: "follow_up", key: "nextStepsCategoryFollowUp" },
  { category: "lifestyle", key: "nextStepsCategoryLifestyle" },
];

// Priority: a mark on the card's edge, plus a stamped label — the design
// mock's ladder (blue = high, amber = moderate, grey = routine). Red stays
// reserved for risk contributions, so priority never masquerades as risk.
const PRIORITY_STYLES: Record<
  NextStepPriority,
  {
    bar: string;
    stamp: string;
    key: "nextStepsPriorityHigh" | "nextStepsPriorityModerate" | "nextStepsPriorityRoutine";
  }
> = {
  high: {
    bar: "bg-blue-700",
    stamp: "border-blue-800/30 bg-blue-50 text-blue-800",
    key: "nextStepsPriorityHigh",
  },
  moderate: {
    bar: "bg-amber-600",
    stamp: "border-amber-600/40 bg-amber-50 text-amber-800",
    key: "nextStepsPriorityModerate",
  },
  routine: {
    bar: "bg-stone-300",
    stamp: "border-stone-300 bg-white text-stone-500",
    key: "nextStepsPriorityRoutine",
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
  translations,
  citationOpen,
  reviewed,
  onToggleCitation,
  onToggleReviewed,
}: {
  step: NextStep;
  factorLabel: string | null;
  translations: Record<string, string>;
  citationOpen: boolean;
  reviewed: boolean;
  onToggleCitation: () => void;
  onToggleReviewed: () => void;
}) {
  const { t } = useI18n();
  const priority = PRIORITY_STYLES[step.priority];
  const citation = step.citation;
  const action = translations[step.action] ?? step.action;
  const detail = step.detail === null ? null : translations[step.detail] ?? step.detail;
  const rationale = translations[step.rationale] ?? step.rationale;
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
              {t(priority.key)}
            </span>
            {factorLabel !== null && (
              <span className="rounded-[3px] border border-stone-200 bg-stone-50 px-1.5 py-0.5 text-xs font-medium text-stone-600">
                {factorLabel}
              </span>
            )}
          </div>
          <h4 className="mt-2.5 text-sm font-semibold text-stone-900">{action}</h4>
          {detail !== null && <p className="mt-1 text-sm text-stone-700">{detail}</p>}

          {citation !== null ? (
            <div className="mt-3">
              <button
                type="button"
                onClick={onToggleCitation}
                aria-expanded={citationOpen}
                className="text-xs font-medium text-stone-600 underline decoration-stone-300 underline-offset-2 transition hover:text-stone-900"
              >
                {t("nextStepsRationaleToggle")(citationOpen)}
              </button>
              {citationOpen && (
                <div className="mt-2">
                  <p className="text-sm text-stone-500">{rationale}</p>
                  <p className="mt-2 font-mono text-[11px] text-stone-400">
                    {citation.url ? (
                      <a
                        href={citation.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="underline decoration-stone-300 underline-offset-2 hover:text-stone-900"
                      >
                        {citation.source}
                      </a>
                    ) : (
                      citation.source
                    )}{" "}
                    · {citation.section}
                  </p>
                  {/* Verbatim quotes are never translated — provenance is the point. */}
                  <blockquote className="mt-1.5 border-l-2 border-blue-800 pl-3 text-sm italic text-stone-600">
                    &ldquo;{citation.quote}&rdquo;
                  </blockquote>
                </div>
              )}
            </div>
          ) : (
            <p className="mt-1 text-sm text-stone-500">{rationale}</p>
          )}
        </div>

        <label className="flex shrink-0 items-center gap-1.5 text-xs font-medium text-stone-500">
          <input
            type="checkbox"
            checked={reviewed}
            onChange={onToggleReviewed}
            className="h-4 w-4 accent-stone-900"
          />
          {t("nextStepsReviewed")}
        </label>
      </div>
    </li>
  );
}

export function NextStepsPanel({
  caseId,
  refreshToken,
}: {
  caseId: string;
  refreshToken: string;
}) {
  const { locale, t } = useI18n();
  const { outcome, load } = useRequestedContext<NextSteps>(JSON.stringify([caseId, refreshToken]));
  const nextSteps = outcome?.status === "loaded" ? outcome.value : null;
  const [openCitations, setOpenCitations] = useState<ReadonlySet<string>>(new Set<string>());
  const [reviewedIds, setReviewedIds] = useState<ReadonlySet<string>>(new Set<string>());

  const steps = nextSteps?.steps ?? [];
  // One batched translation request for all the clinical text this panel shows.
  const translations = useTranslatedTexts(
    steps.flatMap((step) =>
      [
        step.action,
        step.rationale,
        ...(step.detail !== null ? [step.detail] : []),
      ].filter((text) => text.trim().length > 0),
    ),
    locale,
  );

  const isMockModel = nextSteps?.model === "mock";
  const modelBadge = nextSteps ? (
    <Stamp
      tone={isMockModel ? "amber" : "ink"}
      title={t("nextStepsModelTitle")(nextSteps.model)}
    >
      {isMockModel ? t("mockModelBadge") : nextSteps.model}
    </Stamp>
  ) : undefined;

  const terms = riskFactorTerms[locale];

  return (
    // The card fills the column's leftover height (flex-1) so its bottom
    // edge aligns with the snapshot card's in the neighboring column —
    // no dead space beneath when the steps aren't loaded. The 10rem floor
    // keeps it visible when the guidance card crowds the column; between
    // floor and fill, the steps scroll inside the card (ChartSection pins
    // its header while the content div scrolls).
    <ChartSection
      label={t("nextStepsTitle")}
      note={t("nextStepsSubtitle")}
      action={modelBadge}
      className="flex-1 min-h-[10rem]"
    >
      {outcome?.status === "loading" ? (
        <p role="status" className="text-sm text-stone-500">{t("nextStepsLoading")}</p>
      ) : steps.length > 0 ? (
        <div className="space-y-6">
          {CATEGORY_ORDER.map(({ category, key }) => {
            const groupSteps = steps.filter((step) => step.category === category);
            if (groupSteps.length === 0) return null;
            return (
              <div key={category}>
                <SectionLabel>{t(key)}</SectionLabel>
                <ul className="mt-3 space-y-3">
                  {groupSteps.map((step) => (
                    <StepCard
                      key={step.id}
                      step={step}
                      factorLabel={
                        step.factor_key !== null ? terms[step.factor_key] ?? step.factor_key : null
                      }
                      translations={translations}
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
          <p className="text-xs text-stone-400">{t("nextStepsDisclaimer")}</p>
        </div>
      ) : nextSteps ? (
        <p className="text-sm text-stone-400">{t("nextStepsEmpty")}</p>
      ) : (
        <>
          {outcome?.status === "failed" && (
            <p role="status" className="mb-2 text-sm text-stone-500">{t("nextStepsError")}</p>
          )}
          <button
            type="button"
            onClick={() => void load((signal) => getNextSteps(caseId, signal))}
            className="rounded border border-stone-300 px-3 py-1.5 text-sm font-medium text-stone-700 transition-colors hover:bg-stone-100"
          >
            {t("nextStepsLoad")}
          </button>
        </>
      )}
    </ChartSection>
  );
}
