"use client";

/**
 * Patient face sheet: identity, and the factor list where each present
 * factor discloses its verbatim provenance quote on click — evidence is
 * discoverable, not thrown at the reader. Present factors carry a blue dot
 * (a risk mark); absent ones fold into one muted line.
 *
 * Labels come from the localized slug map (riskFactorTerms) with the
 * server's English label as fallback; factor *values* display their
 * translation from the clinical-content flow, while verbatim quotes are
 * NEVER translated.
 */

import type { PatientProfile, RiskFactor } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { ChartSection } from "./chart";

export function PatientFaceCard({
  profile,
  caseId,
  factors,
  translations = {},
}: {
  profile: PatientProfile;
  caseId: string;
  factors: RiskFactor[];
  /** Source-text → translated-text map for factor values (presentation only). */
  translations?: Record<string, string>;
}) {
  const { locale, t } = useI18n();
  const present = factors.filter((factor) => factor.present);
  const absent = factors.filter((factor) => !factor.present);
  const terms = riskFactorTerms[locale];

  const labelFor = (factor: RiskFactor) => terms[factor.key] ?? factor.label;
  const valueFor = (factor: RiskFactor) =>
    factor.value === null ? null : translations[factor.value] ?? factor.value;

  const demographics =
    [
      profile.age !== null ? t("ageYears")(profile.age) : null,
      profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : null,
    ]
      .filter(Boolean)
      .join(" · ") || t("ageSexUnknown");

  return (
    <ChartSection label={t("patientLabel")} className="h-full">
      <h3 className="text-xl font-semibold text-stone-900">
        {profile.name ?? t("unnamedPatient")}
      </h3>
      <p className="mt-1 font-mono text-xs text-stone-500">
        {demographics} · {caseId}
      </p>

      <div className="mt-6">
        <p className="text-xs text-stone-500">{t("factorsSummary")(present.length, factors.length)}</p>
        <ul className="mt-2">
          {present.map((factor) => (
            <li key={factor.key}>
              <details className="group">
                <summary
                  className="flex cursor-pointer list-none items-baseline gap-2.5 py-2 [&::-webkit-details-marker]:hidden"
                  title={t("verbatimEvidence")}
                >
                  {/* A risk mark, not decoration: blue flags this factor. */}
                  <span
                    className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-blue-700"
                    aria-hidden="true"
                  />
                  <p className="min-w-0 flex-1 text-sm text-stone-800">
                    {labelFor(factor)}
                    {valueFor(factor) !== null && (
                      <span className="ml-1.5 text-xs text-stone-500">{valueFor(factor)}</span>
                    )}
                  </p>
                  {factor.quote !== null && (
                    <span
                      className="shrink-0 text-[10px] text-stone-300 transition-transform group-open:rotate-90"
                      aria-hidden="true"
                    >
                      ▸
                    </span>
                  )}
                </summary>
                {factor.quote !== null && (
                  <blockquote className="mb-2 border-l-2 border-blue-800 pl-3 text-sm italic text-stone-600">
                    &ldquo;{factor.quote}&rdquo;
                  </blockquote>
                )}
              </details>
            </li>
          ))}
        </ul>
        {absent.length > 0 && (
          <p className="mt-4 text-xs text-stone-400" title={t("absentFactorTitle")}>
            {t("notDocumented")} {absent.map(labelFor).join(", ")}
          </p>
        )}
      </div>
    </ChartSection>
  );
}
