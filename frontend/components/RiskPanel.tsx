"use client";

/**
 * Risk assessment panel: score, confidence-interval band, top drivers with
 * signed contributions, imputed-fields note, and the model badge
 * ("MOCK MODEL" for the placeholder scorer, otherwise the model's name). Trained models give a point estimate only
 * (no interval) and report drivers as evidence-group contributions in percentage points.
 *
 * Driver features and imputed fields are stable slugs; they display localized
 * labels from driverTerms with the raw slug as fallback.
 */

import type { Driver, RiskAssessment } from "@/lib/types";
import { driverTerms, modelTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { SectionCard, formatPercent, formatTimestamp } from "./ui";

type WithInterval = RiskAssessment & { ci_lower: number; ci_upper: number };

function hasInterval(risk: RiskAssessment): risk is WithInterval {
  return risk.ci_lower !== null && risk.ci_upper !== null;
}

function CiBand({ risk }: { risk: WithInterval }) {
  const { t } = useI18n();
  const left = Math.max(0, Math.min(100, risk.ci_lower * 100));
  const right = Math.max(0, Math.min(100, risk.ci_upper * 100));
  const score = Math.max(0, Math.min(100, risk.score * 100));
  return (
    <div className="mt-4">
      <div className="relative h-3 w-full rounded-full bg-slate-200">
        <div
          className="absolute top-0 h-3 rounded-full bg-teal-300"
          style={{ left: `${left}%`, width: `${Math.max(right - left, 1)}%` }}
        />
        <div
          className="absolute -top-1 h-5 w-1 -translate-x-1/2 rounded-full bg-teal-800"
          style={{ left: `${score}%` }}
          title={t("pointEstimate")(formatPercent(risk.score))}
        />
      </div>
      <div className="relative mt-1.5 h-4 text-[11px] text-slate-500">
        <span className="absolute" style={{ left: `${left}%` }}>
          {formatPercent(risk.ci_lower)}
        </span>
        <span className="absolute" style={{ left: `${right}%`, transform: "translateX(-100%)" }}>
          {formatPercent(risk.ci_upper)}
        </span>
      </div>
      <p className="mt-3 text-xs text-slate-500">
        {t("ciCaption")(formatPercent(risk.ci_lower), formatPercent(risk.ci_upper))}
      </p>
    </div>
  );
}

function DriverRow({
  driver,
  maxAbs,
  showValue,
}: {
  driver: Driver;
  maxAbs: number;
  showValue: boolean;
}) {
  const { locale, t } = useI18n();
  const width = maxAbs > 0 ? (Math.abs(driver.contribution) / maxAbs) * 100 : 0;
  const increases = driver.contribution >= 0;
  const valueText =
    driver.value === null || driver.value === undefined
      ? t("unknownValue")
      : typeof driver.value === "boolean"
        ? driver.value
          ? t("yesValue")
          : t("noValue")
        : String(driver.value);
  const label = driverTerms[locale][driver.feature] ?? driver.feature;
  return (
    <li className="flex items-center gap-3 text-sm">
      <span className="w-32 shrink-0 truncate text-slate-700" title={label}>
        {label}
      </span>
      <div className="h-2 flex-1 rounded-full bg-slate-100">
        <div
          className={`h-2 rounded-full ${increases ? "bg-teal-600" : "bg-slate-400"}`}
          style={{ width: `${Math.max(width, 2)}%` }}
        />
      </div>
      <span
        className={`w-14 shrink-0 text-right font-mono text-xs ${
          increases ? "text-teal-700" : "text-slate-500"
        }`}
      >
        {driver.contribution >= 0 ? "+" : ""}
        {driver.contribution.toFixed(2)}
      </span>
      {showValue && (
        <span className="w-14 shrink-0 text-right text-xs text-slate-400">{valueText}</span>
      )}
    </li>
  );
}

export function RiskPanel({ risk }: { risk: RiskAssessment }) {
  const { locale, t } = useI18n();
  const drivers = [...risk.drivers].sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution),
  );
  const maxAbs = drivers.length > 0 ? Math.max(...drivers.map((d) => Math.abs(d.contribution))) : 0;
  const isMockModel = risk.model === "mock";
  const inPoints = risk.driver_unit === "probability_points"; // evidence-group contributions, no per-feature value
  const terms = driverTerms[locale];
  const named = modelTerms[locale][risk.model]; // a trained model has a short name and a description
  const imputedLabels = risk.imputed_fields.map((field) => terms[field] ?? field);

  return (
    <SectionCard
      title={t("riskTitle")}
      subtitle={t("assessedAt")(formatTimestamp(risk.assessed_at, locale))}
      action={
        <span
          className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${
            isMockModel
              ? "border-amber-300 bg-amber-100 text-amber-800"
              : "border-slate-300 bg-slate-100 text-slate-600"
          }`}
          title={isMockModel ? t("mockModelTitle") : (named?.description ?? t("modelTitle")(risk.model))}
        >
          {isMockModel ? t("mockModelBadge") : (named?.label ?? risk.model)}
        </span>
      }
      className="h-full"
    >
      <div className="flex items-baseline gap-2">
        <span className="text-4xl font-bold tracking-tight text-teal-700">
          {formatPercent(risk.score)}
        </span>
        <span className="text-sm text-slate-500">{t("predictedProbability")}</span>
      </div>

      {hasInterval(risk) ? (
        <CiBand risk={risk} />
      ) : (
        <p className="mt-3 text-xs text-slate-500">{t("noIntervalCaption")}</p>
      )}

      <div className="mt-6">
        <h3 className="mb-2 text-sm font-semibold text-slate-900">{t("topDrivers")}</h3>
        <ul className="space-y-2">
          {drivers.map((driver) => (
            <DriverRow key={driver.feature} driver={driver} maxAbs={maxAbs} showValue={!inPoints} />
          ))}
        </ul>
        <p className="mt-2 text-xs text-slate-400">
          {inPoints ? t("driversCaptionPoints") : t("driversCaption")}
        </p>
      </div>

      {risk.imputed_fields.length > 0 && (
        <p className="mt-4 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
          {t("imputedNote")(risk.imputed_fields.length)}{" "}
          <span className="font-mono">{imputedLabels.join(", ")}</span>
        </p>
      )}
    </SectionCard>
  );
}
