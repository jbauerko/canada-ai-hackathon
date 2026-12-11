"use client";

/**
 * Patient summary strip: identity and the documented risk factors in one
 * bar across the top of the board — the space the old "Add information" bar
 * took. The add-info action rides on the right as a compact button instead
 * of owning a whole strip.
 *
 * The documented factors and demographics render immediately. A generated brief is available on request.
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
import { useRequestedContext } from "@/lib/useRequestedContext";

export function PatientSummaryBar({
  caseId,
  profile,
  factors,
  action,
}: {
  /** The open case: the brief is fetched for it (null = nothing to describe). */
  caseId: string | null;
  profile: PatientProfile;
  factors: RiskFactor[];
  /** Compact action on the right (the add-information button). */
  action?: ReactNode;
}) {
  const { locale, t } = useI18n();
  const terms = riskFactorTerms[locale];
  const containerRef = useRef<HTMLDivElement>(null);
  const contentRef = useRef<HTMLSpanElement>(null);
  const [overflow, setOverflow] = useState(false);
  const key = JSON.stringify([caseId, profile.age, profile.sex, factors.map(({ key, present, value }) => [key, present, value])]);
  const { outcome, load } = useRequestedContext<string>(key);
  const currentBrief = outcome?.status === "loaded" ? outcome.value : null;
  const localizedBrief = useTranslatedText(currentBrief, locale);

  const present = factors.filter((factor) => factor.present);
  const demographics =
    [
      profile.age !== null ? t("ageYears")(profile.age) : null,
      profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : null,
    ]
      .filter(Boolean)
      .join(" · ") || t("ageSexUnknown");
  const factorLine =
    present.length > 0
      ? t("factorsSummary")(present.map((factor) => terms[factor.key] ?? factor.label).join(", "))
      : null;
  const name = profile.name ?? t("unnamedPatient");
  const plain = currentBrief
    ? `${name} · ${currentBrief}`
    : `${name} · ${demographics}${factorLine ? ` · ${factorLine}` : ""}`;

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
  }, [name, demographics, factorLine, localizedBrief]);

  // With the brief, age and sex are inside the description: the separate indicators are gone.
  const line = currentBrief ? (
    <>
      <span className="font-semibold text-stone-900">{name}</span>
      <span className="text-stone-600">{localizedBrief}</span>
    </>
  ) : (
    <>
      <span className="font-semibold text-stone-900">{name}</span>
      <span className="text-stone-500">{demographics}</span>
      {factorLine && <span className="text-stone-600">{factorLine}</span>}
    </>
  );

  return (
    <section className="flex items-center gap-4 rounded-md border border-stone-200 bg-white px-4 py-2">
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
      {caseId && !currentBrief && (
        <div className="flex shrink-0 flex-col items-end gap-1">
          <button
            type="button"
            disabled={outcome?.status === "loading"}
            onClick={() => void load(async (signal) => (await getPatientBrief(caseId, signal)).text.trim())}
            className="rounded border border-stone-300 px-2 py-1 text-xs text-stone-700 transition-colors hover:bg-stone-100 disabled:opacity-60"
          >
            {outcome?.status === "loading" ? t("contextLoading") : t("briefLoad")}
          </button>
          {outcome?.status === "failed" && <p role="status" className="text-xs text-stone-500">{t("contextError")}</p>}
        </div>
      )}
      {action}
    </section>
  );
}
