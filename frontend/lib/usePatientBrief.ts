"use client";

/**
 * The generated one-paragraph patient brief, for the report export. It used to be fetched by the summary bar; the
 * bar is now a static, copyable summary, so the brief lives here and the page hands it to the export.
 *
 * With `limitToKnownFactors` (the clock is scrubbed back) the brief is asked for as of the latest factor documented
 * by then, so the exported report never describes a finding that had not been recorded yet. The result is keyed by
 * its inputs: a stale answer is never shown for a different patient or moment, and a failed fetch leaves it null.
 */

import { useEffect, useState } from "react";
import { getPatientBrief } from "@/lib/api";
import type { PatientProfile, RiskFactor } from "@/lib/types";
import { useI18n } from "@/lib/i18n";
import { useTranslatedText } from "@/lib/i18n/translations";

export function usePatientBrief(
  caseId: string | null,
  profile: PatientProfile | null,
  factors: RiskFactor[],
  limitToKnownFactors: boolean,
): { text: string | null; loading: boolean } {
  const { locale } = useI18n();
  const findings = factors.filter(({ key, present }) => present && key !== "age_over_65");
  const hasFindings = findings.length > 0;
  const asOf = limitToKnownFactors
    ? findings.map(({ updated_at }) => updated_at).sort((a, b) => Date.parse(a) - Date.parse(b) || a.localeCompare(b)).at(-1)
    : undefined;
  const key = JSON.stringify([caseId, asOf, profile?.age, profile?.sex,
    findings.map(({ key: k, label, value }) => [k, label, value])]);
  const [brief, setBrief] = useState<{ key: string; text: string } | null>(null);
  const current = brief?.key === key ? brief.text : null;
  const localized = useTranslatedText(current, locale);

  useEffect(() => {
    if (!caseId || !hasFindings) return;
    const controller = new AbortController();
    void getPatientBrief(caseId, controller.signal, asOf).then(({ text }) => {
      if (!controller.signal.aborted) setBrief({ key, text: text.trim() });
    }).catch(() => {
      // The export goes out without a brief if the generated one is unavailable (an empty answer ends the wait).
      if (!controller.signal.aborted) setBrief({ key, text: "" });
    });
    return () => controller.abort();
  }, [caseId, hasFindings, key, asOf]);

  return {
    text: current ? localized : null,
    // A model brief is on its way: the export waits for it rather than going out without it.
    loading: Boolean(caseId) && hasFindings && current === null,
  };
}
