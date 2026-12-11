"use client";

/**
 * Patient summary strip: identity, the risk call and the five highest-driving
 * findings — one "Label: finding" line each — in a static bar across the top
 * of the board, the copyable counterpart of the risk panel beneath it. The
 * add-info action rides on the right; the copy button writes the displayed
 * lines to the clipboard as plain text.
 */

import { useEffect, useState, type ReactNode } from "react";
import { fallbackDecision, HIGH_RISK_DISPLAY } from "@/lib/flags";
import type { Decision, PatientProfile, RiskAssessment, RiskFactor, Snapshot } from "@/lib/types";
import { driverTerms, riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { formatPercent } from "./ui";

/** How many drivers the summary carries; the panel below has the full set. */
const SUMMARY_DRIVERS = 5;

/** The latest tracing's meaningful findings, humanized: "Atrial fibrillation", "ST elevation (anterior)". */
function ecgSummary(snapshot: Snapshot | null): string | undefined {
  const ecgs = snapshot?.ecgs ?? [];
  if (ecgs.length === 0) return undefined;
  const findings = ecgs.reduce((a, b) => (b.hours >= a.hours ? b : a)).findings;
  const meaningful: string[] = [];
  const rhythm = findings.rhythm?.trim();
  if (rhythm) meaningful.push(rhythm);
  const st = findings.st_segment?.trim();
  if (st === "Elevation") meaningful.push("ST elevation");
  else if (st === "Depression") meaningful.push("ST depression");
  const tWave = findings.t_wave?.trim();
  if (tWave === "Inverted") meaningful.push("T-wave inversion");
  else if (tWave === "Peaked") meaningful.push("peaked T waves");
  else if (tWave === "Nonspecific abnormality") meaningful.push("nonspecific T-wave abnormality");
  const qWave = findings.q_wave?.trim();
  if (qWave === "Pathological") meaningful.push("pathological Q waves");
  const conduction = findings.conduction_abnormality?.trim();
  if (conduction && conduction !== "None") meaningful.push(conduction);
  const region = findings.affected_region?.trim();
  if (region && region !== "None") {
    const last = meaningful.at(-1);
    if (last?.startsWith("ST")) meaningful[meaningful.length - 1] = `${last} (${region.toLowerCase()})`;
    else meaningful.push(region.toLowerCase());
  }
  return meaningful.length > 0 ? meaningful.join(", ") : undefined;
}

/** The latest resulted troponin with its unit; "result pending" until one exists. */
function troponinSummary(snapshot: Snapshot | null, pending: string): string | undefined {
  const troponins = (snapshot?.labs ?? []).filter((lab) => lab.test_name.toLowerCase().includes("troponin"));
  if (troponins.length === 0) return undefined;
  const last = troponins
    .filter((lab) => lab.status === "resulted" && lab.value !== null)
    .sort((a, b) => a.resulted_hours - b.resulted_hours)
    .at(-1);
  return last ? `${last.value} ${last.unit}` : pending;
}

/** Triage heart rate and blood pressure. */
function vitalsSummary(snapshot: Snapshot | null): string | undefined {
  const first = snapshot?.vitals[0];
  if (!first) return undefined;
  const parts: string[] = [];
  if (first.values.hr != null) parts.push(`HR ${first.values.hr}`);
  if (first.values.sbp != null) {
    parts.push(first.values.dbp != null ? `BP ${first.values.sbp}/${first.values.dbp}` : `BP ${first.values.sbp}`);
  }
  return parts.length > 0 ? parts.join(", ") : undefined;
}

/** Every resulted non-troponin lab, latest per test: "creatinine 90 umol/L, glucose 5.2 mmol/L". */
function labsSummary(snapshot: Snapshot | null): string | undefined {
  const latest = new Map<string, string>();
  for (const lab of (snapshot?.labs ?? [])
    .filter((lab) => lab.status === "resulted" && lab.value !== null)
    .filter((lab) => !lab.test_name.toLowerCase().includes("troponin"))
    .sort((a, b) => a.resulted_hours - b.resulted_hours)) {
    latest.set(lab.test_name, `${lab.test_name} ${lab.value} ${lab.unit}`);
  }
  const items = [...latest.values()];
  return items.length > 0 ? items.join(", ") : undefined;
}

export function PatientSummaryBar({
  profile,
  factors,
  risk,
  decision,
  snapshot,
  action,
}: {
  profile: PatientProfile;
  factors: RiskFactor[];
  /** The primary model's estimate at the shown moment; null when none exists (the risk line is omitted). */
  risk: RiskAssessment | null;
  /** The binary call for `risk`; absent only for the offline mock case, which falls back to the default threshold. */
  decision?: Decision | null;
  /** The structured record at the shown moment: the WHAT behind each driver group label. */
  snapshot: Snapshot | null;
  /** Compact action on the right (the add-information button). */
  action?: ReactNode;
}) {
  const { locale, t } = useI18n();
  const terms = riskFactorTerms[locale];
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  const name = profile.name ?? t("unnamedPatient");
  const demographics =
    [
      profile.age !== null ? t("ageYears")(profile.age) : null,
      profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : null,
    ]
      .filter(Boolean)
      .join(" · ") || t("ageSexUnknown");

  // The salient finding behind each driver label, curated from the record.
  const driverFindings: Record<string, string | undefined> = {
    ECG: ecgSummary(snapshot),
    Troponin: troponinSummary(snapshot, t("scrubPending")),
    Vitals: vitalsSummary(snapshot),
    "Laboratory results": labsSummary(snapshot),
    "Presenting complaint": snapshot?.complaint || undefined,
    "Medical history": snapshot?.comorbidities.length ? snapshot.comorbidities.join(", ") : undefined,
    "Admission reason": snapshot?.admission_reasons.length ? snapshot.admission_reasons.join(", ") : undefined,
    "Imaging orders":
      snapshot && snapshot.imaging.length > 0
        ? [...new Set(snapshot.imaging.map((order) => order.modality))].join(", ")
        : undefined,
  };

  // The five highest-driving groups with something on record (Demographics
  // is the age/sex line above; a group with no recorded finding stays off
  // the summary entirely — no bare labels).
  const rankedFindings = risk
    ? [...risk.drivers]
        .map((driver) => ({ driver, finding: driverFindings[driver.feature] }))
        .filter(({ driver, finding }) => driver.feature !== "Demographics" && finding)
        .sort((a, b) => Math.abs(b.driver.contribution) - Math.abs(a.driver.contribution))
        .slice(0, SUMMARY_DRIVERS)
    : [];
  const driverLines = rankedFindings.map(
    ({ driver, finding }) => `${driverTerms[locale][driver.feature] ?? driver.feature}: ${finding}`,
  );

  // Until an estimate exists, the documented factors carry the summary.
  const documented = factors
    .filter(({ key, present }) => present && key !== "age_over_65")
    .map((factor) => {
      const label = terms[factor.key] ?? factor.label;
      return factor.value ? `${label} (${factor.value})` : label;
    });
  const factorsSentence =
    documented.length > 0
      ? t("factorsSummary")(documented.join(", "))
      : null;

  const call = risk ? (decision ?? fallbackDecision(risk.score)) : null;
  const high = !!call && call.probability >= HIGH_RISK_DISPLAY;

  // Copy what the bar shows — the same lines, in the active locale.
  const copyText = [
    name,
    demographics,
    call ? `${t("confidenceLabel")}: ${formatPercent(call.probability)}` : null,
    ...driverLines,
    risk ? null : factorsSentence ?? t("noDocumentedFactors"),
  ]
    .filter(Boolean)
    .join("\n");

  const copy = () => {
    void navigator.clipboard?.writeText(copyText).then(() => setCopied(true)).catch(() => {
      // Clipboard unavailable: the button simply doesn't flip.
    });
  };

  return (
    <section className="rounded-md border border-stone-200 bg-white px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1 space-y-1 text-sm">
          <p className="font-semibold text-stone-900">{name}</p>
          <p className="text-stone-600">{demographics}</p>
          {call && (
            <p>
              <span className="text-stone-600">{t("confidenceLabel")}: </span>
              <span
                className={`font-mono font-semibold ${high ? "text-red-700" : call.flagged ? "text-blue-700" : "text-stone-800"}`}
              >
                {formatPercent(call.probability)}
              </span>
            </p>
          )}
          {driverLines.map((line) => (
            <p key={line} className="text-stone-600">
              {line}
            </p>
          ))}
          {!risk && (factorsSentence ?? t("noDocumentedFactors")) && (
            <p className="text-stone-600">{factorsSentence ?? t("noDocumentedFactors")}</p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            onClick={copy}
            aria-label={copied ? t("summaryCopied") : t("copySummary")}
            title={copied ? t("summaryCopied") : t("copySummary")}
            className="rounded-[4px] border border-stone-300 p-1.5 text-stone-600 transition hover:bg-stone-100 hover:text-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
          >
            {copied ? (
              <svg
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth={1.5}
                stroke="currentColor"
                aria-hidden="true"
                className="h-4 w-4"
              >
                <path d="M20 6 9 17l-5-5" />
              </svg>
            ) : (
              <svg
                xmlns="http://www.w3.org/2000/svg"
                fill="none"
                viewBox="0 0 24 24"
                strokeWidth={1.5}
                stroke="currentColor"
                aria-hidden="true"
                className="h-4 w-4"
              >
                <rect width="14" height="14" x="8" y="8" rx="2" />
                <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
              </svg>
            )}
          </button>
          {action}
        </div>
      </div>
    </section>
  );
}
