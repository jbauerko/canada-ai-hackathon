"use client";

import { useEffect, useState } from "react";
import { getFactorOverview } from "@/lib/api";
import type { FactorOverview, PatientProfile, RiskFactor } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { ChartSection } from "./chart";

const AGE_FACTOR = "age_over_65";

export function PatientFaceCard({
  profile,
  caseId,
  factors,
}: {
  profile: PatientProfile;
  caseId: string;
  factors: RiskFactor[];
}) {
  const { locale, t } = useI18n();
  const present = factors.filter((factor) => factor.present);
  const absent = factors.filter((factor) => !factor.present && factor.key !== AGE_FACTOR);
  const terms = riskFactorTerms[locale];
  const factorSignature = present.map(({ key }) => key).sort().join("|");
  const overviewKey = `${caseId}:${factorSignature}`;
  const [overview, setOverview] = useState<{ key: string; result: FactorOverview } | null>(null);

  useEffect(() => {
    if (!factorSignature) return;
    let active = true;
    getFactorOverview(caseId)
      .then((result) => {
        if (active && [...result.factor_keys].sort().join("|") === factorSignature) {
          setOverview({ key: overviewKey, result });
        }
      })
      .catch(() => { /* The chart already displays a local summary. */ });
    return () => { active = false; };
  }, [caseId, factorSignature, overviewKey]);

  const labelFor = (factor: RiskFactor) => terms[factor.key] ?? factor.label;
  const generated = overview?.key === overviewKey ? overview.result : null;
  const orderedKeys = generated?.factor_keys ?? present.map(({ key }) => key);
  const labels = orderedKeys.filter((key) => key !== AGE_FACTOR).map((key) => {
    const label = terms[key] ?? present.find((factor) => factor.key === key)?.label ?? key;
    return label.charAt(0).toLocaleLowerCase(locale) + label.slice(1);
  });
  const factorList = new Intl.ListFormat(locale).format(labels);
  const age = orderedKeys.includes(AGE_FACTOR) ? profile.age : null;
  const summary = age !== null
    ? t("factorsWithAge")(age, factorList)
    : (locale === "en" && generated?.text) || (factorList ? t("factorsSummary")(factorList) : t("noDocumentedFactors"));

  const demographics =
    [
      profile.age !== null ? t("ageYears")(profile.age) : null,
      profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : null,
    ]
      .filter(Boolean)
      .join(" · ") || t("ageSexUnknown");

  return (
    <ChartSection label={t("patientLabel")} className="h-full">
      <h3 className="text-lg font-semibold text-stone-900">
        {profile.name ?? t("unnamedPatient")}
      </h3>
      <p className="mt-1 font-mono text-xs text-stone-500">
        {demographics} · {caseId}
      </p>

      <div className="mt-3">
        <p className="text-sm text-stone-700">{summary}</p>
        {absent.length > 0 && (
          <p className="mt-2 text-xs text-stone-400" title={t("absentFactorTitle")}>
            {t("notDocumented")} {absent.map(labelFor).join(", ")}
          </p>
        )}
      </div>
    </ChartSection>
  );
}
