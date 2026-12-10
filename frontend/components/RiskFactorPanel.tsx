"use client";

/**
 * Risk factor chips. Present factors are highlighted with the accent color;
 * absent ones are muted. Hovering or clicking a highlighted factor reveals its
 * verbatim evidence quote (provenance) from the clinical notes.
 *
 * Labels come from the localized slug map (riskFactorTerms) with the server's
 * English label as fallback; factor *values* display their translation from
 * the clinical-content flow, while verbatim quotes are NEVER translated.
 */

import { useState } from "react";
import type { RiskFactor } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { SectionCard } from "./ui";

export function RiskFactorPanel({
  factors,
  translations = {},
}: {
  factors: RiskFactor[];
  /** Source-text → translated-text map for factor values (presentation only). */
  translations?: Record<string, string>;
}) {
  const { locale, t } = useI18n();
  const [selected, setSelected] = useState<string | null>(null);
  const present = factors.filter((f) => f.present);
  const absent = factors.filter((f) => !f.present);
  const selectedFactor = present.find((f) => f.key === selected) ?? null;
  const terms = riskFactorTerms[locale];

  const labelFor = (factor: RiskFactor) => terms[factor.key] ?? factor.label;
  const valueFor = (factor: RiskFactor) =>
    factor.value === null ? null : translations[factor.value] ?? factor.value;

  return (
    <SectionCard
      title={t("riskFactorsTitle")}
      subtitle={t("riskFactorCount")(present.length, absent.length)}
    >
      <div className="flex flex-wrap gap-2">
        {factors.map((factor) =>
          factor.present ? (
            <button
              key={factor.key}
              type="button"
              onClick={() => setSelected(selected === factor.key ? null : factor.key)}
              title={factor.quote ?? undefined}
              className={`rounded-full border px-3 py-1.5 text-sm font-medium transition ${
                selected === factor.key
                  ? "border-teal-700 bg-teal-700 text-white"
                  : "border-teal-300 bg-teal-50 text-teal-800 hover:border-teal-600 hover:bg-teal-100"
              }`}
            >
              {labelFor(factor)}
            </button>
          ) : (
            <span
              key={factor.key}
              className="cursor-default rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-400"
              title={t("absentFactorTitle")}
            >
              {labelFor(factor)}
            </span>
          ),
        )}
      </div>
      {selectedFactor && (
        <figure className="mt-4 rounded-xl border border-teal-200 bg-teal-50/60 p-4">
          <div className="mb-1.5 flex items-center justify-between gap-3">
            <span className="text-sm font-semibold text-teal-900">{labelFor(selectedFactor)}</span>
            {valueFor(selectedFactor) && (
              <span className="text-xs text-teal-700">{valueFor(selectedFactor)}</span>
            )}
          </div>
          <blockquote className="text-sm italic text-slate-700">
            &ldquo;{selectedFactor.quote}&rdquo;
          </blockquote>
          <figcaption className="mt-2 text-xs text-slate-500">{t("verbatimEvidence")}</figcaption>
        </figure>
      )}
    </SectionCard>
  );
}
