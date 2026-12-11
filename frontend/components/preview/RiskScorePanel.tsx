"use client";

/**
 * DESIGN MOCK (/preview): risk assessment as the chart's "rhythm strip"
 * document — the score in ECG red with an inline strip under it, the
 * confidence band, and three ruled disclosure rows (drivers, evidence
 * quotes, unknown inputs). Red appears only as a risk mark here; chrome
 * stays ink. The score is set in mono: it is data.
 *
 * English-only by design; the /preview mock intentionally skips lib/i18n.
 */

import { useState, type ReactNode } from "react";
import type { Driver, RiskAssessment, RiskFactor } from "@/lib/types";
import { ChartSection, EcgStrip, Stamp } from "./chart";

// TODO(i18n): every literal string in this file needs an i18n key in production.

/** English display labels for the mock fixture's driver-feature slugs. */
const DRIVER_LABELS: Record<string, string> = {
  age: "Age",
  smoking: "Smoking",
  hypertension: "Hypertension",
  hyperlipidemia: "Hyperlipidemia",
  family_history_cad: "Family history of CAD",
  obesity: "Obesity",
  diabetes: "Diabetes",
};

// The interval is null for trained models that give a point estimate only (see lib/types.ts).
type WithInterval = RiskAssessment & { ci_lower: number; ci_upper: number };

function hasInterval(risk: RiskAssessment): risk is WithInterval {
  return risk.ci_lower !== null && risk.ci_upper !== null;
}

function CiBand({ risk }: { risk: WithInterval }) {
  const left = Math.max(0, Math.min(100, risk.ci_lower * 100));
  const right = Math.max(0, Math.min(100, risk.ci_upper * 100));
  const score = Math.max(0, Math.min(100, risk.score * 100));
  return (
    <div>
      <div className="relative h-2 w-full rounded-[2px] border border-stone-200 bg-stone-50">
        <div
          className="absolute top-0 h-full border-x border-red-800/40 bg-red-700/10"
          style={{ left: `${left}%`, width: `${Math.max(right - left, 1)}%` }}
        />
        <div
          className="absolute -top-[3px] h-[calc(100%+6px)] w-[2px] -translate-x-1/2 bg-red-700"
          style={{ left: `${score}%` }}
          title={`Point estimate ${Math.round(risk.score * 100)}%`}
        />
      </div>
      <div className="relative mt-1.5 h-4 font-mono text-[11px] text-stone-500">
        <span className="absolute" style={{ left: `${left}%` }}>
          {Math.round(risk.ci_lower * 100)}%
        </span>
        <span className="absolute" style={{ left: `${right}%`, transform: "translateX(-100%)" }}>
          {Math.round(risk.ci_upper * 100)}%
        </span>
      </div>
      <p className="mt-2 text-xs text-stone-500">90% confidence interval</p>
    </div>
  );
}

function DriverRow({ driver, maxAbs }: { driver: Driver; maxAbs: number }) {
  const width = maxAbs > 0 ? (Math.abs(driver.contribution) / maxAbs) * 100 : 0;
  const increases = driver.contribution >= 0;
  const valueText =
    driver.value === null || driver.value === undefined
      ? "unknown"
      : typeof driver.value === "boolean"
        ? driver.value
          ? "yes"
          : "no"
        : String(driver.value);
  const label = DRIVER_LABELS[driver.feature] ?? driver.feature;
  return (
    <li className="flex items-center gap-3 text-sm">
      <span className="w-32 shrink-0 truncate text-stone-700" title={label}>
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
        {valueText}
      </span>
    </li>
  );
}

/** A ruled disclosure row: label + chevron on a hairline, content below. */
function Accordion({
  title,
  defaultOpen = false,
  children,
}: {
  title: string;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="mt-4 border-t border-stone-100 pt-3">
      <button
        type="button"
        onClick={() => setOpen((previous) => !previous)}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-3 text-left"
      >
        <span className="text-sm font-semibold text-stone-800">{title}</span>
        <span
          className={`shrink-0 text-stone-400 transition-transform ${
            open ? "rotate-90" : ""
          }`}
          aria-hidden="true"
        >
          ▸
        </span>
      </button>
      {open && <div className="mt-3">{children}</div>}
    </div>
  );
}

export function RiskScorePanel({
  risk,
  factors,
}: {
  risk: RiskAssessment;
  factors: RiskFactor[];
}) {
  const presentFactors = factors.filter((factor) => factor.present);
  const drivers = [...risk.drivers].sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution),
  );
  const maxAbs =
    drivers.length > 0 ? Math.max(...drivers.map((d) => Math.abs(d.contribution))) : 0;
  const isMockModel = risk.model === "mock";
  const assessed = new Date(risk.assessed_at);
  const assessedText = Number.isNaN(assessed.getTime())
    ? risk.assessed_at
    : assessed.toLocaleString("en", {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });

  return (
    <ChartSection
      label="Heart-attack risk"
      note={`Assessed ${assessedText}`}
      action={
        <Stamp tone={isMockModel ? "amber" : "ink"} title="Risk comes from the placeholder mock scorer; the real model lands later">
          {isMockModel ? "Mock model" : risk.model}
        </Stamp>
      }
      className="h-full"
    >
      {/* The score is the one red number on the page: it is the risk mark. */}
      <div className="flex items-baseline gap-3">
        <span className="font-mono text-6xl font-semibold tracking-tight text-red-700">
          {Math.round(risk.score * 100)}%
        </span>
        <span className="max-w-[16ch] text-sm leading-snug text-stone-500">
          predicted acute-MI probability
        </span>
      </div>

      {/* Signature detail: the chart's rhythm strip under the score. */}
      <div className="mt-4">
        <EcgStrip beats={4} />
      </div>

      <div className="mt-4">
        {hasInterval(risk) && <CiBand risk={risk} />}
      </div>

      <Accordion title="What's driving this score" defaultOpen={true}>
        <ul className="space-y-2">
          {drivers.map((driver) => (
            <DriverRow key={driver.feature} driver={driver} maxAbs={maxAbs} />
          ))}
        </ul>
        <p className="mt-2 text-xs text-stone-400">
          Signed log-odds contributions — the model&rsquo;s deterministic explanation.
        </p>
      </Accordion>

      <Accordion title="Evidence behind the factors">
        <div className="space-y-4">
          {presentFactors.map((factor) => (
            <div key={factor.key}>
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="text-sm font-medium text-stone-900">{factor.label}</span>
                {factor.value !== null && (
                  <span className="text-xs text-stone-500">{factor.value}</span>
                )}
              </div>
              {factor.quote !== null && (
                <blockquote className="mt-1.5 border-l-2 border-red-800 pl-3 text-sm italic text-stone-600">
                  &ldquo;{factor.quote}&rdquo;
                </blockquote>
              )}
            </div>
          ))}
        </div>
        <p className="mt-2 text-xs text-stone-400">Verbatim quotes from the patient&rsquo;s notes.</p>
      </Accordion>

      <Accordion title="What we don't know yet">
        <div className="flex flex-wrap gap-2">
          {risk.imputed_fields.map((field) => (
            <span
              key={field}
              className="rounded-[3px] border border-stone-200 bg-stone-50 px-1.5 py-0.5 font-mono text-[11px] text-stone-500"
            >
              {field}
            </span>
          ))}
        </div>
        <p className="mt-3 text-xs text-stone-500">
          Missing inputs widen the confidence interval — uncertainty is surfaced, never hidden.
        </p>
      </Accordion>
    </ChartSection>
  );
}
