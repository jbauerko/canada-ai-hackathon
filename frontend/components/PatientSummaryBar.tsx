"use client";

/**
 * Patient summary strip: identity and the documented risk factors in one
 * bar across the top of the board — the space the old "Add information" bar
 * took. The add-info action rides on the right as a compact button instead
 * of owning a whole strip.
 *
 * The documented factors and demographics render immediately while the generated brief loads.
 *
 * When the line doesn't fit the width, it becomes a ticker: the content
 * scrolls horizontally in a seamless loop and pauses on hover. Measurement
 * is live (ResizeObserver), so a short summary sits still and a long one
 * ticks, whatever the window size.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { getPatientBrief } from "@/lib/api";
import type { PatientProfile, RiskFactor } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { useTranslatedText } from "@/lib/i18n/translations";

export function PatientSummaryBar({
  caseId,
  profile,
  factors,
  limitBriefToKnownFactors = false,
  action,
}: {
  /** The open case: the brief is fetched for it (null = nothing to describe). */
  caseId: string | null;
  profile: PatientProfile;
  factors: RiskFactor[];
  limitBriefToKnownFactors?: boolean;
  action?: (brief: string | null) => ReactNode;
}) {
  const { locale, t } = useI18n();
  const terms = riskFactorTerms[locale];
  const containerRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLSpanElement>(null);
  const [overflow, setOverflow] = useState(false);
  const findings = factors.filter(({ key, present }) => present && key !== "age_over_65");
  const hasFindings = findings.length > 0;
  const briefAsOf = limitBriefToKnownFactors
    ? findings.map(({ updated_at }) => updated_at).sort((a, b) => Date.parse(a) - Date.parse(b) || a.localeCompare(b)).at(-1)
    : undefined;
  const key = JSON.stringify([caseId, briefAsOf, profile.age, profile.sex,
    findings.map(({ key, label, value }) => [key, label, value])]);
  const [brief, setBrief] = useState<{ key: string; text: string } | null>(null);
  const currentBrief = brief?.key === key ? brief.text : null;
  const localizedBrief = useTranslatedText(currentBrief, locale);

  useEffect(() => {
    if (!caseId || !hasFindings) return;
    const controller = new AbortController();
    void getPatientBrief(caseId, controller.signal, briefAsOf).then(({ text }) => {
      if (!controller.signal.aborted) setBrief({ key, text: text.trim() });
    }).catch(() => {
      // Keep the documented summary visible if the generated brief is unavailable.
    });
    return () => controller.abort();
  }, [caseId, hasFindings, key, briefAsOf]);

  const demographics =
    [
      profile.age !== null ? t("ageYears")(profile.age) : null,
      profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : null,
    ]
      .filter(Boolean)
      .join(" · ") || t("ageSexUnknown");
  const factorLine =
    hasFindings
      ? t("factorsSummary")(findings.map((factor) => terms[factor.key] ?? factor.label).join(", "))
      : null;
  const name = profile.name ?? t("unnamedPatient");
  const description = currentBrief ? localizedBrief : demographics;
  const plain = [name, description, currentBrief ? null : factorLine].filter(Boolean).join(" · ");

  // Ticker only when the line doesn't fit; measured, so short summaries sit still.
  useEffect(() => {
    const container = containerRef.current;
    const content = contentRef.current;
    if (!container || !content) return;
    const check = () => setOverflow(content.offsetWidth > container.clientWidth + 1);
    check();
    const observer = new ResizeObserver(check);
    observer.observe(container);
    observer.observe(content);
    return () => observer.disconnect();
  }, [plain]);

  const line = (
    <>
      <span className="font-semibold text-stone-900">{name}</span>
      <span className="text-stone-600">{description}</span>
      {!currentBrief && factorLine && <span className="text-stone-600">{factorLine}</span>}
    </>
  );

  return (
    <section className="flex flex-wrap items-center gap-2 rounded-md border border-stone-200 bg-white px-4 py-2 sm:gap-4">
      <div ref={containerRef} className="relative min-w-0 flex-1 overflow-hidden" title={plain}>
        <div
          className={`flex w-max items-baseline gap-4 ${
            overflow ? "animate-ticker hover:[animation-play-state:paused]" : ""
          }`}
        >
          <span
            ref={contentRef}
            className="flex items-baseline gap-4 whitespace-nowrap pr-4 text-sm"
          >
            {line}
          </span>
          {overflow && (
            <span
              aria-hidden="true"
              className="flex items-baseline gap-4 whitespace-nowrap pr-4 text-sm"
            >
              {line}
            </span>
          )}
        </div>
      </div>
      {action?.(currentBrief ? localizedBrief : null)}
    </section>
  );
}
