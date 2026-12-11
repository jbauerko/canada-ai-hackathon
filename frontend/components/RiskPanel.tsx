"use client";

/**
 * The risk panel displays the model's MI risk factor and its review flag.
 *
 * Each driver pairs its signed model contribution with the recorded values available at the scoring cutoff.
 */

import { useState } from "react";
import { fallbackDecision, HIGH_RISK_DISPLAY } from "@/lib/flags";
import type { Decision, Disagreement, Driver, PatientProfile, RiskAssessment } from "@/lib/types";
import { driverTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { ChartSection, Disclosure, Stamp } from "./chart";
import { formatPercent, formatTimestamp } from "./ui";

/** Drivers that show directly; the rest stay one disclosure away. */
const VISIBLE_DRIVERS = 10;

/** Contributions above this many points are the big movers: bold label, elaboration beneath. The
 *  smaller drivers carry no elaboration row — their recorded values ride the hover tooltip. */
const MAJOR_CONTRIBUTION = 6;

/** However small the contributions, at least this many of the top drivers always read in full. */
const ALWAYS_FULL = 2;

function DriverRow({
  driver,
  maxAbs,
  evidence,
  source,
  inPoints,
  full = false,
}: {
  driver: Driver;
  maxAbs: number;
  /** Recorded values at the scoring cutoff; when empty the raw model value stands in. */
  evidence: string[];
  /** Which recorded resource supplied the evidence, shown on hover. */
  source?: string;
  inPoints: boolean;
  /** Read in full whatever the contribution (the top drivers get this): bold label, elaboration beneath. */
  full?: boolean;
}) {
  const { locale, t } = useI18n();
  const width = maxAbs > 0 ? (Math.abs(driver.contribution) / maxAbs) * 100 : 0;
  const increases = driver.contribution >= 0;
  const major = full || Math.abs(driver.contribution) > MAJOR_CONTRIBUTION;
  const values = evidence.length > 0
    ? evidence
    : [driver.value == null
      ? t("unknownValue")
      : typeof driver.value === "boolean"
        ? (driver.value ? t("yesValue") : t("noValue"))
        : String(driver.value)];
  const label = driverTerms[locale][driver.feature] ?? driver.feature;
  // Below the threshold the elaboration moves into the tooltip; the row keeps its height.
  const hover = major
    ? source
    : [values.join(" · "), source].filter(Boolean).join(" — ") || undefined;
  return (
    <li className="text-xs" title={hover}>
      <div className="flex items-baseline justify-between gap-2">
        <span className={`min-w-0 break-words ${major ? "font-semibold text-stone-900" : "font-medium text-stone-800"}`}>
          {label}
        </span>
        <span className={`shrink-0 font-mono ${major ? "font-semibold " : ""}${increases ? "text-stone-800" : "text-stone-600"}`}>
          {increases ? "+" : ""}{driver.contribution.toFixed(2)}{inPoints ? " pp" : ""}
        </span>
      </div>
      {/* The recorded value reads under the label — but only for the big movers — inline,
          values joined by middots even when the driver carries more than one. */}
      {major && <p className="mt-0.5 text-stone-600">{values.join(" · ")}</p>}
      <div className="mt-1 h-[3px] border-t border-dotted border-stone-300" aria-hidden="true">
        <div
          className={`-mt-[2px] h-[3px] transition-[width] ${
            major
              ? increases ? "bg-stone-900" : "bg-stone-600"
              : increases ? "bg-stone-800" : "bg-stone-400"
          }`}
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
  recordedSources,
  profile,
}: {
  risk: RiskAssessment;
  /** The binary call. Absent only for the offline mock case, which falls back to the default threshold. */
  decision?: Decision | null;
  /** The narrow model's score, when it scored the patient: revealed by the comparison toggle. */
  narrowRisk?: RiskAssessment | undefined;
  /** Narrow-vs-embedding state at the same moment; supplies the flag threshold when present. */
  narrowDisagreement?: Disagreement | null;
  recordedValues?: Record<string, string>;
  /** Provenance per evidence group (backend `driver_sources`): the resource behind each recorded value. */
  recordedSources?: Record<string, string>;
  profile: PatientProfile;
}) {
  const { locale, t } = useI18n();
  const call = decision ?? fallbackDecision(risk.score);
  // A 50%+ probability is the alarm tier: red over the ordinary blue accent.
  const high = call.probability >= HIGH_RISK_DISPLAY;
  // The narrow model's own call, from its score against the threshold — never inherited from the full model's.
  const narrowThreshold = narrowDisagreement?.threshold ?? call.threshold;
  const narrowFlagged = narrowRisk ? narrowRisk.score >= narrowThreshold : call.flagged;
  const narrowHigh = narrowRisk ? narrowRisk.score >= HIGH_RISK_DISPLAY : false;
  // Either model can flag the patient. The headline follows whichever does; the score and bar stay the full model's
  // own, so a narrow-only flag is named under the headline rather than shown as a contradiction.
  const raisedByNarrow = Boolean(narrowRisk) && narrowFlagged && !call.flagged;
  const flagged = call.flagged || raisedByNarrow;
  // The narrow model's figures open by themselves when it flags the patient. A clinician's own choice holds until the
  // narrow call itself changes (a new result, or the clock moving), then the default applies again.
  const [narrowChoice, setNarrowChoice] = useState<{ flagged: boolean; show: boolean } | null>(null);
  const autoShow = Boolean(narrowRisk) && narrowFlagged;
  const showNarrow = narrowChoice && narrowChoice.flagged === autoShow ? narrowChoice.show : autoShow;
  const setShowNarrow = (show: boolean) => setNarrowChoice({ flagged: autoShow, show });
  const drivers = [...risk.drivers].sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution),
  );
  const topDrivers = drivers.slice(0, VISIBLE_DRIVERS);
  // The top drivers always read in full (whatever their contribution); above the threshold, the
  // big movers do too. They fill the grid's cells; everything smaller packs into the space they leave.
  const majorDrivers = topDrivers.filter((driver, index) =>
    index < ALWAYS_FULL || Math.abs(driver.contribution) > MAJOR_CONTRIBUTION);
  const minorDrivers = topDrivers.filter((driver, index) =>
    index >= ALWAYS_FULL && Math.abs(driver.contribution) <= MAJOR_CONTRIBUTION);
  const restDrivers = drivers.slice(VISIBLE_DRIVERS);
  const recordedAge = profile.age == null ? undefined : t("ageYears")(profile.age);
  const recordedSex = profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : undefined;
  const evidenceFor = (feature: string): string[] => {
    if (feature === "Demographics") return [recordedAge, recordedSex].filter(Boolean) as string[];
    if (feature === "age") return recordedAge ? [recordedAge] : [];
    if (feature === "sex") return recordedSex ? [recordedSex] : [];
    const recorded = recordedValues?.[feature];
    return recorded ? [recorded] : [];
  };
  // Hover provenance: the backend's source sentence per group; profile-derived
  // rows name the profile. A row without recorded evidence carries no tooltip.
  const sourceFor = (feature: string): string | undefined =>
    feature === "Demographics" || feature === "age" || feature === "sex"
      ? t("profileSource")
      : recordedSources?.[feature];
  const rowProps = (driver: Driver, full = false) => {
    const evidence = evidenceFor(driver.feature);
    return {
      driver,
      maxAbs,
      evidence,
      source: evidence.length > 0 ? sourceFor(driver.feature) : undefined,
      inPoints,
      full,
    };
  };
  const maxAbs = drivers.length > 0 ? Math.max(...drivers.map((d) => Math.abs(d.contribution))) : 0;
  const isMockModel = risk.model === "mock";
  const inPoints = risk.driver_unit === "probability_points";
  const terms = driverTerms[locale];
  const imputedLabels = risk.imputed_fields.map((field) => terms[field] ?? field);

  return (
    <ChartSection>
      {/* The document spans the page: verdict and factor read as one band,
          the drivers fill the width beneath it in two columns. */}
      <div>
        <div className="flex flex-wrap items-baseline justify-between gap-x-8 gap-y-1">
          <div>
            <p
              className={`text-2xl font-semibold leading-tight tracking-tight transition-colors 2xl:text-3xl ${
                high ? "text-red-700" : flagged ? "text-blue-700" : "text-stone-900"
              }`}
            >
              {flagged ? t("verdictInvestigate") : t("verdictNotFlagged")}
            </p>
            {raisedByNarrow && <p className="mt-0.5 text-xs text-stone-600">{t("flaggedByNarrow")}</p>}
          </div>
          <div className="flex items-baseline gap-3">
            <span className="text-xs text-stone-500">{t("confidenceLabel")}</span>
            <span
              className={`font-mono text-2xl font-semibold tracking-tighter transition-colors ${high ? "text-red-700" : call.flagged ? "text-blue-700" : "text-stone-800"}`}
            >
              {formatPercent(call.probability)}
            </span>
          </div>
        </div>
        <div className="mt-2 h-1.5 w-full rounded-[2px] bg-stone-100" role="presentation">
          <div
            className={`h-full rounded-[2px] transition-[width,background-color] ${high ? "bg-red-700" : call.flagged ? "bg-blue-700" : "bg-stone-700"}`}
            style={{ width: `${Math.max(2, Math.min(100, call.probability * 100))}%` }}
          />
        </div>

        {/* The narrow model sits behind a toggle: the second risk factor
            appears on demand — its score and bar, toned by its own call. No
            verdict word: a threshold flag next to a lower percentage reads
            as a contradiction; the number carries it. */}
        {narrowRisk && (
          <div className="mt-3">
            <label className="flex cursor-pointer select-none items-center gap-2 text-xs text-stone-600">
              <input
                type="checkbox"
                className="peer sr-only"
                checked={showNarrow}
                onChange={(event) => setShowNarrow(event.currentTarget.checked)}
              />
              <span
                aria-hidden="true"
                className={`relative h-4 w-7 rounded-[3px] border transition-colors peer-focus-visible:ring-2 peer-focus-visible:ring-stone-900/20 ${
                  showNarrow ? "border-stone-800 bg-stone-800" : "border-stone-300 bg-white"
                }`}
              >
                <span
                  className={`absolute left-0.5 top-1/2 h-2.5 w-2.5 -translate-y-1/2 rounded-[2px] transition-all ${
                    showNarrow ? "translate-x-3 bg-white" : "bg-stone-400"
                  }`}
                />
              </span>
              {t("scrubModelNarrow")}
            </label>
            {showNarrow && (
              <div className="mt-2">
                <div className="flex justify-end">
                  <span
                    className={`font-mono text-lg font-semibold tracking-tighter ${
                      narrowHigh ? "text-red-700" : narrowFlagged ? "text-blue-700" : "text-stone-800"
                    }`}
                  >
                    {formatPercent(narrowRisk.score)}
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-full rounded-[2px] bg-stone-100" role="presentation">
                  <div
                    className={`h-full rounded-[2px] transition-[width,background-color] ${narrowHigh ? "bg-red-700" : narrowFlagged ? "bg-blue-700" : "bg-stone-700"}`}
                    style={{ width: `${Math.max(2, Math.min(100, narrowRisk.score * 100))}%` }}
                  />
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* The explanation is on the board, not behind a click: the big movers
          show directly in full cells, the smaller drivers flow horizontally
          through the space they leave — wrapped inside the one free cell when
          an odd count of majors frees a single half-space, across the full
          width when the majors end evenly — and everything past the top ten
          stays one disclosure away. */}
      <div className="mt-4">
        <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">{t("topDrivers")}</h3>
        <ul className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
          {majorDrivers.map((driver) => (
            <DriverRow key={driver.feature} {...rowProps(driver, true)} />
          ))}
          {minorDrivers.length > 0 && (
            <li className={`min-w-0 ${majorDrivers.length % 2 === 0 ? "sm:col-span-2" : ""}`}>
              <ul className="flex flex-wrap gap-x-6 gap-y-1.5">
                {minorDrivers.map((driver) => (
                  <DriverRow key={driver.feature} {...rowProps(driver)} />
                ))}
              </ul>
            </li>
          )}
        </ul>
        {restDrivers.length > 0 && (
          <Disclosure summary={t("remainingDrivers")(restDrivers.length)}>
            <ul className="grid gap-x-8 gap-y-2 sm:grid-cols-2">
              {restDrivers.map((driver) => (
                <DriverRow key={driver.feature} {...rowProps(driver)} />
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

      {/* The stamp-style header is gone; the assessed time reads small at the
          bottom, with the mock badge (if any) beside it. */}
      <div className="mt-3 flex items-center justify-between gap-3">
        <p className="text-xs text-stone-400">{t("assessedAt")(formatTimestamp(risk.assessed_at, locale))}</p>
        {isMockModel ? (
          <Stamp tone="amber" title={t("mockModelTitle")}>
            {t("mockModelBadge")}
          </Stamp>
        ) : null}
      </div>
    </ChartSection>
  );
}
