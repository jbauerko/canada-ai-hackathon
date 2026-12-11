"use client";

/**
 * Risk assessment as the page's hero document — the first thing seen. The
 * score in ECG blue (the one blue figure on the page), the chart's rhythm
 * strip, and the confidence band stand alone; the deterministic
 * explanation (drivers, unknown inputs) collapses behind disclosure rows —
 * discoverable, never thrown at the reader. The score is set in mono: it
 * is data.
 *
 * Driver features and imputed fields are stable slugs; they display
 * localized labels from driverTerms with the raw slug as fallback. A
 * trained model also has a short localized name and description
 * (modelTerms) that replaces the raw id in the stamp. The interval is
 * null for trained models that give a point estimate only;
 * evidence-group models (driver_unit "probability_points") hide the
 * per-feature value column.
 */

import type { Driver, RiskAssessment } from "@/lib/types";
import { driverTerms, modelTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { ChartSection, Disclosure, EcgStrip, Stamp } from "./chart";
import { formatPercent, formatTimestamp } from "./ui";

// The interval is null for trained models that give a point estimate only (see lib/types.ts).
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
    <div>
      <div className="relative h-2 w-full rounded-[2px] border border-stone-200 bg-stone-50">
        <div
          className="absolute top-0 h-full border-x border-blue-800/40 bg-blue-700/10"
          style={{ left: `${left}%`, width: `${Math.max(right - left, 1)}%` }}
        />
        <div
          className="absolute -top-[3px] h-[calc(100%+6px)] w-[2px] -translate-x-1/2 bg-blue-700"
          style={{ left: `${score}%` }}
          title={t("pointEstimate")(formatPercent(risk.score))}
        />
      </div>
      <div className="relative mt-1.5 h-4 font-mono text-[11px] text-stone-500">
        <span className="absolute" style={{ left: `${left}%` }}>
          {formatPercent(risk.ci_lower)}
        </span>
        <span className="absolute" style={{ left: `${right}%`, transform: "translateX(-100%)" }}>
          {formatPercent(risk.ci_upper)}
        </span>
      </div>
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
      <span className="w-36 shrink-0 truncate text-stone-700" title={label}>
        {label}
      </span>
      <div className="h-[3px] flex-1 border-t border-dotted border-stone-300">
        <div
          className={`-mt-[2px] h-[4px] ${increases ? "bg-stone-800" : "bg-stone-400"}`}
          style={{ width: `${Math.max(width, 2)}%` }}
        />
      </div>
      <span
        className={`w-14 shrink-0 text-right font-mono text-xs ${
          increases ? "text-stone-800" : "text-stone-400"
        }`}
      >
        {driver.contribution >= 0 ? "+" : ""}
        {driver.contribution.toFixed(2)}
      </span>
      <span className="w-14 shrink-0 text-right font-mono text-xs text-stone-400">
        {showValue ? valueText : ""}
      </span>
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
  const named = modelTerms[locale][risk.model]; // a trained model has a short localized name and description
  const terms = driverTerms[locale];
  const imputedLabels = risk.imputed_fields.map((field) => terms[field] ?? field);

  return (
    <ChartSection
      label={t("riskTitle")}
      note={t("assessedAt")(formatTimestamp(risk.assessed_at, locale))}
      action={
        <Stamp
          tone={isMockModel ? "amber" : "ink"}
          title={isMockModel ? t("mockModelTitle") : (named?.description ?? t("modelTitle")(risk.model))}
        >
          {isMockModel ? t("mockModelBadge") : (named?.label ?? risk.model)}
        </Stamp>
      }
    >
      {/* The estimate — the one blue figure on the page. */}
      <div className="flex flex-wrap items-baseline gap-3">
        <span className="font-mono text-7xl font-semibold tracking-tighter text-blue-700">
          {formatPercent(risk.score)}
        </span>
        <span className="text-sm text-stone-500">{t("predictedProbability")}</span>
      </div>

      {/* Signature detail: the chart's rhythm strip under the score. */}
      <div className="mt-4">
        <EcgStrip beats={6} />
      </div>

      <div className="mt-4">
        {hasInterval(risk) ? (
          <CiBand risk={risk} />
        ) : (
          <p className="text-xs text-stone-500">{t("noIntervalCaption")}</p>
        )}
      </div>

      <div className="mt-2">
        <Disclosure summary={t("topDrivers")}>
          <ul className="space-y-2">
            {drivers.map((driver) => (
              <DriverRow
                key={driver.feature}
                driver={driver}
                maxAbs={maxAbs}
                showValue={!inPoints}
              />
            ))}
          </ul>
        </Disclosure>
        {imputedLabels.length > 0 && (
          <Disclosure summary={t("unknownInputs")(imputedLabels.length)}>
            <div className="flex flex-wrap gap-2">
              {imputedLabels.map((label) => (
                <span
                  key={label}
                  className="rounded-[3px] border border-stone-200 bg-stone-50 px-1.5 py-0.5 font-mono text-[11px] text-stone-500"
                >
                  {label}
                </span>
              ))}
            </div>
          </Disclosure>
        )}
      </div>
    </ChartSection>
  );
}
