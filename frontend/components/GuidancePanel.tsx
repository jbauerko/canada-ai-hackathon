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
 * synchronously in the effect. While a new key loads the previous card
 * stays visible (dimmed) — stale-while-revalidate, so switching patients
 * never collapses the panel to a loading line. Failures stay panel-local —
 * this card is optional context and never propagates to the page's error
 * banner. The narrative may be translated for display (canonical English
 * renders until the swap); citation quotes are verbatim guideline text
 * and are NEVER translated.
 */

import { useEffect, useState } from "react";
import { getGuidance } from "@/lib/api";
import type { Guidance } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { useTranslatedText } from "@/lib/i18n/translations";
import { ChartSection, Stamp } from "./chart";

/**
 * Narrative with [n] citation markers rendered as superscript references.
 * Splitting on /\[(\d+)\]/ turns "claim [1] claim [2]" into alternating
 * text / digit-group parts; a translation that drops the markers yields
 * plain text parts only, which still render.
 */
function Narrative({ text }: { text: string }) {
  const parts = text.split(/\[(\d+)\]/);
  return (
    <p className="text-sm leading-relaxed text-stone-700">
      {parts.map((part, index) =>
        index % 2 === 1 ? (
          <sup key={index} className="ml-0.5 font-semibold text-stone-800">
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
  const current = outcome.key === fetchKey && !outcome.failed ? outcome.guidance : null;
  // Stale-while-revalidate: while the next key's guidance loads, the previous
  // card stays on screen (dimmed, below) instead of the panel collapsing to
  // a loading line and back — switching patients must not flicker.
  const guidance = current ?? (busy && !outcome.failed ? outcome.guidance : null);

  // Presentation-only translation of the narrative; citation quotes are
  // verbatim and never go through this flow.
  const narrative = useTranslatedText(guidance?.narrative ?? null, locale);

  const isMockModel = guidance?.model === "mock";
  const modelBadge = guidance ? (
    <Stamp
      tone={isMockModel ? "amber" : "ink"}
      title={t("guidanceModelTitle")(guidance.model)}
    >
      {isMockModel ? t("mockModelBadge") : guidance.model}
    </Stamp>
  ) : undefined;

  const empty =
    guidance !== null &&
    (guidance.narrative.trim().length === 0 || guidance.citations.length === 0);

  const terms = riskFactorTerms[locale];

  return (
    <ChartSection
      label={t("guidanceTitle")}
      note={t("guidanceSubtitle")}
      action={modelBadge}
    >
      {failed ? (
        <p className="text-sm text-stone-400">{t("guidanceError")}</p>
      ) : empty ? (
        <p className="text-sm text-stone-400">{t("guidanceEmpty")}</p>
      ) : guidance ? (
        <div className={busy ? "opacity-60 transition-opacity" : undefined}>
          <Narrative text={narrative} />
          <div className="mt-6">
            <h3 className="text-sm font-semibold text-stone-900">{t("guidanceCitations")}</h3>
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
                      <span className="font-semibold text-stone-800">[{index + 1}]</span>
                      {factorLabel && (
                        <span className="font-medium text-stone-700">{factorLabel}</span>
                      )}
                      <span className="font-mono text-[11px] text-stone-400">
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
                      </span>
                    </div>
                    <blockquote className="mt-1.5 border-l-2 border-blue-800 pl-3 text-sm italic text-stone-600">
                      &ldquo;{citation.quote}&rdquo;
                    </blockquote>
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      ) : (
        <p className="text-sm text-stone-400">{t("guidanceLoading")}</p>
      )}
    </ChartSection>
  );
}
