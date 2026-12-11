"use client";

/** The guideline card: a short guideline context and the guideline-based
 *  next-steps checklist, both loaded as soon as the patient opens (the backend
 *  caches each by its inputs, so reopening a patient is instant). Every claim
 *  is grounded in a machine-validated verbatim citation, kept folded until
 *  asked for so the checklist gets the room. "Reviewed" boxes are local state. */

import { useEffect, useState } from "react";
import { getGuidance, getNextSteps } from "@/lib/api";
import type { Guidance, NextStep, NextStepCategory, NextSteps, NextStepPriority } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { useTranslatedText, useTranslatedTexts } from "@/lib/i18n/translations";
import { useRequestedContext } from "@/lib/useRequestedContext";
import { ChartSection, SectionLabel } from "./chart";
import { SkeletonText } from "./Skeleton";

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

/** One verbatim source excerpt, small: provenance on demand, never translated. */
function SourceQuote({ citation, marker }: {
  citation: NonNullable<NextStep["citation"]>;
  marker?: number;
}) {
  return (
    <div className="mt-1.5">
      <p className="font-mono text-[10px] text-stone-400">
        {marker !== undefined && <span className="mr-1 font-semibold text-stone-600">[{marker}]</span>}
        {citation.url ? (
          <a href={citation.url} target="_blank" rel="noopener noreferrer"
            className="underline decoration-stone-300 underline-offset-2 hover:text-stone-900">
            {citation.source}
          </a>
        ) : citation.source}{" "}
        · {citation.section}
      </p>
      <blockquote className="mt-1 border-l-2 border-blue-800 pl-2 text-xs italic text-stone-600">
        &ldquo;{citation.quote}&rdquo;
      </blockquote>
    </div>
  );
}

/** Narrative with its [n] markers as small superscripts; a translation that
 *  drops the markers still renders as plain text. */
function Narrative({ text, clamped }: { text: string; clamped: boolean }) {
  const parts = text.split(/\[(\d+)\]/);
  return (
    <p className={`text-sm leading-relaxed text-stone-700 ${clamped ? "line-clamp-3" : ""}`}>
      {parts.map((part, index) =>
        index % 2 === 1 ? <sup key={index} className="ml-0.5 text-[10px] text-stone-500">{part}</sup> : part)}
    </p>
  );
}

/** One compact suggestion row (renders as an <li> — always used inside a
 *  <ul>): stamp, action and factor share the first line, the detail rides
 *  beneath it, smaller. */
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
      className={`relative overflow-hidden rounded-md border border-stone-200 bg-white py-1.5 pl-3.5 pr-2 ${
        reviewed ? "opacity-60" : ""
      }`}
    >
      {/* Priority mark: bar clipped to the card's left edge. */}
      <span aria-hidden="true" className={`absolute inset-y-0 left-0 w-[2px] ${priority.bar}`} />
      <div className="flex items-start gap-2.5">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <span
              className={`inline-flex items-center rounded-[3px] border px-1 py-px font-mono text-[10px] font-medium uppercase tracking-[0.06em] ${priority.stamp}`}
            >
              {t(priority.key)}
            </span>
            <h4 className="text-sm font-semibold leading-snug text-stone-900">{action}</h4>
            {factorLabel !== null && (
              <span className="rounded-[3px] border border-stone-200 bg-stone-50 px-1 py-px text-[10px] font-medium text-stone-600">
                {factorLabel}
              </span>
            )}
          </div>
          {detail !== null && <p className="mt-0.5 text-xs leading-snug text-stone-700">{detail}</p>}

          {citation !== null ? (
            <div className="mt-0.5">
              <button
                type="button"
                onClick={onToggleCitation}
                aria-expanded={citationOpen}
                className="text-[10px] font-medium text-stone-600 underline decoration-stone-300 underline-offset-2 transition hover:text-stone-900"
              >
                {t("nextStepsRationaleToggle")(citationOpen)}
              </button>
              {citationOpen && (
                <div className="mt-1">
                  <p className="text-[11px] text-stone-500">{rationale}</p>
                  <SourceQuote citation={citation} />
                </div>
              )}
            </div>
          ) : (
            <p className="mt-0.5 text-[11px] leading-snug text-stone-500">{rationale}</p>
          )}
        </div>

        {/* Just the box — the card stays narrow; the label rides on the tooltip. */}
        <label className="mt-0.5 flex shrink-0 items-center" title={t("nextStepsReviewed")}>
          <input
            type="checkbox"
            checked={reviewed}
            onChange={onToggleReviewed}
            aria-label={t("nextStepsReviewed")}
            className="h-4 w-4 accent-stone-900"
          />
        </label>
      </div>
    </li>
  );
}

export function GuidelinesPanel({
  caseId,
  refreshToken,
  onGuidance,
}: {
  caseId: string;
  refreshToken: string;
  /** The loaded guideline context, for the clinical handoff export. */
  onGuidance?: (guidance: Guidance) => void;
}) {
  const { locale, t } = useI18n();
  const key = JSON.stringify([caseId, refreshToken]);
  const context = useRequestedContext<Guidance>(key);
  const checklist = useRequestedContext<NextSteps>(key);
  const guidance = context.outcome?.status === "loaded" ? context.outcome.value : null;
  const nextSteps = checklist.outcome?.status === "loaded" ? checklist.outcome.value : null;
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [openCitations, setOpenCitations] = useState<ReadonlySet<string>>(new Set<string>());
  const [reviewedIds, setReviewedIds] = useState<ReadonlySet<string>>(new Set<string>());

  // One action, no button: both requests go out as soon as the patient (or its inputs) changes.
  // The backend answers from its cache when the inputs are unchanged.
  useEffect(() => {
    void context.load(async (signal) => {
      const result = await getGuidance(caseId, signal);
      if (!signal.aborted) onGuidance?.(result);
      return result;
    });
    void checklist.load((signal) => getNextSteps(caseId, signal));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reload only when the inputs change
  }, [key]);

  const retry = () => {
    if (context.outcome?.status === "failed") void context.load(async (signal) => {
      const result = await getGuidance(caseId, signal);
      if (!signal.aborted) onGuidance?.(result);
      return result;
    });
    if (checklist.outcome?.status === "failed") void checklist.load((signal) => getNextSteps(caseId, signal));
  };

  const narrative = useTranslatedText(guidance?.narrative ?? null, locale);
  const steps = nextSteps?.steps ?? [];
  // One batched translation request for all the clinical text the checklist shows.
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

  const terms = riskFactorTerms[locale];
  const loading = context.outcome?.status === "loading" || checklist.outcome?.status === "loading";
  const failed = context.outcome?.status === "failed" || checklist.outcome?.status === "failed";
  const hasNarrative = guidance !== null && guidance.narrative.trim().length > 0 && guidance.citations.length > 0;

  return (
    // Fills its column; the header stays pinned and the content scrolls inside.
    <ChartSection
      label={t("nextStepsTitle")}
      className="min-h-[20rem] flex-1"
    >
      {hasNarrative && (
        <div className="mb-4">
          <Narrative text={narrative} clamped={!sourcesOpen} />
          <button
            type="button"
            onClick={() => setSourcesOpen((open) => !open)}
            aria-expanded={sourcesOpen}
            className="mt-1 text-[11px] font-medium text-stone-500 underline decoration-stone-300 underline-offset-2 hover:text-stone-900"
          >
            {t("guidelinesSources")(guidance.citations.length, sourcesOpen)}
          </button>
          {sourcesOpen && (
            <ul className="mt-1 space-y-2">
              {guidance.citations.map((citation, index) => (
                <li key={`${index}-${citation.source}`}><SourceQuote citation={citation} marker={index + 1} /></li>
              ))}
            </ul>
          )}
        </div>
      )}
      {checklist.outcome?.status === "loading" ? (
        <SkeletonText lines={7} />
      ) : steps.length > 0 ? (
        <div className="space-y-4">
          {CATEGORY_ORDER.map(({ category, key: labelKey }) => {
            const groupSteps = steps.filter((step) => step.category === category);
            if (groupSteps.length === 0) return null;
            return (
              <div key={category}>
                <SectionLabel>{t(labelKey)}</SectionLabel>
                <ul className="mt-1.5 space-y-1.5">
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
        </div>
      ) : nextSteps ? (
        <p className="text-sm text-stone-400">{t("nextStepsEmpty")}</p>
      ) : null}
      {!loading && failed && (
        <p role="status" className="mt-2 text-sm text-stone-500">
          {t("nextStepsError")}{" "}
          <button type="button" onClick={retry} className="underline">{t("scoreRetry")}</button>
        </p>
      )}
    </ChartSection>
  );
}
