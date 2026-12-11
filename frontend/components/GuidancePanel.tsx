"use client";

/**
 * Guideline context card — what the retrieved guideline passages say about
 * the patient's documented factors. A SEPARATE clinician-facing layer from
 * the risk score's deterministic explanation (RiskAssessment.drivers in
 * RiskPanel): the guidance endpoint never receives the score or drivers.
 *
 * Fetches GET /cases/{case_id}/guidance, refetching whenever the case
 * grows (refreshToken changes after each new entry's re-assessment).
 * The fetch outcome is stored against the key it was fetched for and the
 * busy/error states are derived from the current key, so no state is set
 * synchronously in the effect. Failures stay panel-local — this card is
 * optional context and never propagates to the page's error banner. The
 * narrative may be translated for display (canonical English renders
 * until the swap); citation quotes are verbatim guideline text and are
 * NEVER translated.
 */

import { useEffect, useState } from "react";
import { getGuidance } from "@/lib/api";
import type { Guidance } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { useTranslatedText } from "@/lib/i18n/translations";
import { SectionCard } from "./ui";

/**
 * Narrative with [n] citation markers rendered as superscript references.
 * Splitting on /\[(\d+)\]/ turns "claim [1] claim [2]" into alternating
 * text / digit-group parts; a translation that drops the markers yields
 * plain text parts only, which still render.
 */
function Narrative({ text }: { text: string }) {
  const parts = text.split(/\[(\d+)\]/);
  return (
    <p className="text-sm leading-relaxed text-slate-700">
      {parts.map((part, index) =>
        index % 2 === 1 ? (
          <sup key={index} className="ml-0.5 font-semibold text-teal-700">
            {part}
          </sup>
        ) : (
          part
        ),
      )}
    </p>
  );
}

/** The fetch outcome, tagged with the (caseId, refreshToken) key it belongs to. */
interface FetchOutcome {
  key: string;
  guidance: Guidance | null; // null when the call failed
  failed: boolean;
}

export function GuidancePanel({
  caseId,
  refreshToken,
}: {
  caseId: string;
  /** Changes when the case grows, so guidance refetches after each re-assessment. */
  refreshToken: string;
}) {
  const { locale, t } = useI18n();
  const fetchKey = `${caseId}|${refreshToken}`;
  const [outcome, setOutcome] = useState<FetchOutcome>({
    key: "",
    guidance: null,
    failed: false,
  });

  useEffect(() => {
    let stale = false;
    getGuidance(caseId)
      .then((result) => {
        if (stale) return;
        setOutcome({ key: fetchKey, guidance: result, failed: false });
      })
      .catch(() => {
        // Panel-local only: optional context, never a page-level error.
        if (stale) return;
        setOutcome({ key: fetchKey, guidance: null, failed: true });
      });
    return () => {
      stale = true;
    };
  }, [caseId, fetchKey]);

  // Derived view of the fetch: busy covers the initial mount and every
  // refresh (the stored outcome belongs to a previous key).
  const busy = outcome.key !== fetchKey;
  const failed = outcome.key === fetchKey && outcome.failed;
  const guidance = outcome.key === fetchKey && !outcome.failed ? outcome.guidance : null;

  // Presentation-only translation of the narrative; citation quotes are
  // verbatim and never go through this flow.
  const narrative = useTranslatedText(guidance?.narrative ?? null, locale);

  const isMockModel = guidance?.model === "mock";
  const modelBadge = guidance ? (
    <span
      className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${
        isMockModel
          ? "border-amber-300 bg-amber-100 text-amber-800"
          : "border-slate-300 bg-slate-100 text-slate-600"
      }`}
      title={t("guidanceModelTitle")(guidance.model)}
    >
      {isMockModel ? t("mockModelBadge") : guidance.model}
    </span>
  ) : undefined;

  const empty =
    guidance !== null &&
    (guidance.narrative.trim().length === 0 || guidance.citations.length === 0);

  const terms = riskFactorTerms[locale];

  return (
    <SectionCard title={t("guidanceTitle")} subtitle={t("guidanceSubtitle")} action={modelBadge}>
      {busy ? (
        <p className="text-sm text-slate-400">{t("guidanceLoading")}</p>
      ) : failed ? (
        <p className="text-sm text-slate-400">{t("guidanceError")}</p>
      ) : empty ? (
        <p className="text-sm text-slate-400">{t("guidanceEmpty")}</p>
      ) : guidance ? (
        <>
          <Narrative text={narrative} />
          <div className="mt-6">
            <h3 className="text-sm font-semibold text-slate-900">{t("guidanceCitations")}</h3>
            <p className="mt-0.5 text-xs text-slate-400">{t("guidanceCitationNote")}</p>
            <ul className="mt-3 space-y-4">
              {guidance.citations.map((citation, index) => {
                // citations[i] backs marker [i+1]; show the number for reference.
                const factorLabel =
                  citation.factor_key === null
                    ? null
                    : terms[citation.factor_key] ?? citation.factor_key;
                return (
                  <li key={`${index}-${citation.source}`}>
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs">
                      <span className="font-semibold text-teal-700">[{index + 1}]</span>
                      {factorLabel && (
                        <span className="font-medium text-slate-700">{factorLabel}</span>
                      )}
                      <span className="text-slate-400">
                        {citation.url ? (
                          <a
                            href={citation.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="underline decoration-slate-300 underline-offset-2 hover:text-teal-700"
                          >
                            {citation.source}
                          </a>
                        ) : (
                          citation.source
                        )}{" "}
                        · {citation.section}
                      </span>
                    </div>
                    <blockquote className="mt-1.5 border-l-2 border-teal-300 pl-3 text-sm italic text-slate-600">
                      &ldquo;{citation.quote}&rdquo;
                    </blockquote>
                  </li>
                );
              })}
            </ul>
          </div>
        </>
      ) : (
        <p className="text-sm text-slate-400">{t("guidanceLoading")}</p>
      )}
    </SectionCard>
  );
}
