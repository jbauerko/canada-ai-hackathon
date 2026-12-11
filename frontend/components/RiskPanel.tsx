"use client";

/**
 * The risk panel displays the model's estimated MI probability and its review flag.
 *
 * Each driver pairs its signed model contribution with the recorded values available at the scoring cutoff.
 */

import { fallbackDecision, HIGH_RISK_DISPLAY } from "@/lib/flags";
import type { Decision, Disagreement, Driver, PatientProfile, RiskAssessment } from "@/lib/types";
import { driverTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { ChartSection, Disclosure, EcgStrip, Stamp } from "./chart";
import { formatPercent, formatTimestamp } from "./ui";

function DriverRow({
  driver,
  maxAbs,
  evidence,
  inPoints,
}: {
  driver: Driver;
  maxAbs: number;
  evidence?: string;
  inPoints: boolean;
}) {
  const { locale, t } = useI18n();
  const width = maxAbs > 0 ? (Math.abs(driver.contribution) / maxAbs) * 100 : 0;
  const increases = driver.contribution >= 0;
  const valueText = evidence ?? (driver.value == null
    ? t("unknownValue")
    : typeof driver.value === "boolean"
      ? (driver.value ? t("yesValue") : t("noValue"))
      : String(driver.value));
  const label = driverTerms[locale][driver.feature] ?? driver.feature;
  return (
    <li className="text-xs">
      <div className="flex items-baseline justify-between gap-2">
        <div className="min-w-0 break-words">
          <span className="font-medium text-stone-800">{label}</span>
          <span className="text-stone-600"> · {valueText}</span>
        </div>
        <span className={`shrink-0 font-mono ${increases ? "text-stone-800" : "text-stone-600"}`}>
          {increases ? "+" : ""}{driver.contribution.toFixed(2)}{inPoints ? " pp" : ""}
        </span>
      </div>
      <div className="mt-1 h-[3px] border-t border-dotted border-stone-300" aria-hidden="true">
        <div
          className={`-mt-[2px] h-[3px] transition-[width] ${increases ? "bg-stone-800" : "bg-stone-400"}`}
          style={{ width: `${width}%` }}
        />
      </div>
    </li>
  );
}

export function RiskPanel({
  risk,
  decision,
  narrowRisk,
  narrowDisagreement,
  recordedValues,
  profile,
}: {
  risk: RiskAssessment;
  /** The binary call. Absent only for the offline mock case, which falls back to the default threshold. */
  decision?: Decision | null;
  /** The narrow model's score, when it scored the patient: shown as a permanent comparison line, never a popup. */
  narrowRisk?: RiskAssessment | undefined;
  /** Narrow-vs-embedding state at the same moment (kind/delta/narrow_flagged). */
  narrowDisagreement?: Disagreement | null;
  recordedValues?: Record<string, string>;
  profile: PatientProfile;
}) {
  const { locale, t } = useI18n();
  const call = decision ?? fallbackDecision(risk.score);
  // A 50%+ probability is the alarm tier: red over the ordinary blue accent.
  const high = call.probability >= HIGH_RISK_DISPLAY;
  // The narrow comparison line's state: identical height in every state so the document never resizes.
  const mismatch = !!narrowDisagreement && narrowDisagreement.kind !== "none";
  const narrowFlagged = narrowDisagreement ? narrowDisagreement.narrow_flagged : call.flagged;
  const raised = mismatch && !!narrowDisagreement?.raises_flag;
  const delta = narrowDisagreement?.delta ?? 0;
  const drivers = [...risk.drivers].sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution),
  );
  const topDrivers = drivers.slice(0, 3);
  const recordedAge = profile.age == null ? undefined : t("ageYears")(profile.age);
  const recordedSex = profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : undefined;
  const evidenceFor = (feature: string) => {
    if (feature === "Demographics") return [recordedAge, recordedSex].filter(Boolean).join(" · ") || undefined;
    if (feature === "age") return recordedAge;
    if (feature === "sex") return recordedSex;
    return recordedValues?.[feature];
  };
  const maxAbs = drivers.length > 0 ? Math.max(...drivers.map((d) => Math.abs(d.contribution))) : 0;
  const isMockModel = risk.model === "mock";
  const inPoints = risk.driver_unit === "probability_points";
  const terms = driverTerms[locale];
  const imputedLabels = risk.imputed_fields.map((field) => terms[field] ?? field);

  return (
    <ChartSection
      label={t("riskTitle")}
      note={t("assessedAt")(formatTimestamp(risk.assessed_at, locale))}
      noteClassName="hidden 2xl:block"
      action={
        // Only the mock scorer is badged; trained models don't need a stamp.
        isMockModel ? (
          <Stamp tone="amber" title={t("mockModelTitle")}>
            {t("mockModelBadge")}
          </Stamp>
        ) : undefined
      }
    >
      <div>
        <p
          className={`text-2xl font-semibold leading-tight tracking-tight transition-colors 2xl:text-3xl ${
            high ? "text-red-700" : call.flagged ? "text-blue-700" : "text-stone-900"
          }`}
        >
          {call.flagged ? t("verdictInvestigate") : t("verdictNotFlagged")}
        </p>
        <div className="mt-1.5 flex items-baseline gap-3">
          <span className="text-xs text-stone-500">{t("confidenceLabel")}</span>
          <span
            className={`font-mono text-2xl font-semibold tracking-tighter transition-colors ${high ? "text-red-700" : call.flagged ? "text-blue-700" : "text-stone-800"}`}
          >
            {formatPercent(call.probability)}
          </span>
        </div>
        <div className="mt-2 h-1.5 w-full rounded-[2px] bg-stone-100" role="presentation">
          <div
            className={`h-full rounded-[2px] transition-[width,background-color] ${high ? "bg-red-700" : call.flagged ? "bg-blue-700" : "bg-stone-700"}`}
            style={{ width: `${Math.max(2, Math.min(100, call.probability * 100))}%` }}
          />
        </div>
        <p className="mt-1.5 text-xs text-stone-400">{t("flaggedAtNote")(formatPercent(call.threshold))}</p>

      {/* The narrow model as a permanent comparison line inside this document —
          never a separate popup, so nothing appears or resizes when the two
          models' relationship changes while scrubbing. One line in every
          state; amber only when the narrow model is the more concerned one. */}
      {narrowRisk && (
        <p className="mt-2 min-h-[2.5rem] text-xs leading-5">
          <span className="text-stone-500">{t("scrubModelNarrow")}</span>{" "}
          <span
            className={`font-semibold ${
              raised ? "text-amber-800" : narrowFlagged ? "text-stone-800" : "text-stone-500"
            }`}
          >
            {narrowFlagged ? t("verdictInvestigate") : t("verdictNotFlagged")}
          </span>{" "}
          <span className="font-mono text-stone-600">{formatPercent(narrowRisk.score)}</span>
          {mismatch && (
            <span className={`ml-1.5 font-mono ${raised ? "text-amber-800" : "text-stone-500"}`}>
              Δ {delta >= 0 ? "+" : ""}
              {Math.round(delta * 100)} pp
            </span>
          )}
        </p>
      )}
      </div>

      {/* Signature detail: the chart's rhythm strip under the call. */}
      <div className="mt-2">
        <EcgStrip beats={6} className="!h-10" />
      </div>

      {/* The explanation is on the board, not behind a click: the top drivers
          show directly, the rest stay one disclosure away. */}
      <div className="mt-3">
        <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">{t("topDrivers")}</h3>
        <ul className="space-y-2">
          {topDrivers.map((driver) => (
            <DriverRow
              key={driver.feature}
              driver={driver}
              maxAbs={maxAbs}
              evidence={evidenceFor(driver.feature)}
              inPoints={inPoints}
            />
          ))}
        </ul>
        {drivers.length > 3 && (
          <Disclosure summary={t("allDrivers")(drivers.length)}>
            <ul className="space-y-2">
              {drivers.slice(3).map((driver) => (
                <DriverRow key={driver.feature} driver={driver} maxAbs={maxAbs} evidence={evidenceFor(driver.feature)} inPoints={inPoints} />
              ))}
            </ul>
          </Disclosure>
        )}
        {imputedLabels.length > 0 && (
          <p className="mt-2 text-xs text-stone-400">
            {t("unknownInputs")(imputedLabels.length)} — {imputedLabels.join(", ")}
          </p>
        )}
      </div>
    </ChartSection>
  );
}
