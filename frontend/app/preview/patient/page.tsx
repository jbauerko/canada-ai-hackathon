"use client";

/**
 * DESIGN PREVIEW (/preview/patient) — the overhauled patient page, mock data
 * only. The risk assessment is the hero: the document opens with the score
 * in ECG red, its confidence interval, the estimate's evolution across the
 * growing timeline (the product's core claim — see lib/preview-data.ts,
 * PREVIEW_RISK_HISTORY), and the deterministic driver explanation. Identity,
 * evidence, timeline and guideline next steps follow as compact ruled
 * documents. Same "printed chart" direction as /preview (DESIGN.md) — this
 * page is the risk-first refinement of that first draft.
 *
 * Everything renders from the canned fixture; the page never calls the
 * backend. English-only by design; TODO(i18n) — the production rebuild
 * wires the lib/i18n system back in.
 *
 * Typography is scoped like /preview: IBM Plex Sans on the container, and
 * IBM Plex Mono by overriding the theme's --font-geist-mono variable for
 * this subtree, so `font-mono` renders Plex Mono here without touching the
 * root layout the live pages share.
 */

import type { Driver, Entry, EntryType, RiskAssessment, RiskFactor } from "@/lib/types";
import { PREVIEW_CASE, PREVIEW_NEXT_STEPS, PREVIEW_RISK, PREVIEW_RISK_HISTORY } from "@/lib/preview-data";
import { IBM_Plex_Mono, IBM_Plex_Sans } from "next/font/google";
import Link from "next/link";
import { EcgStrip, PAPER, ChartSection, Stamp, sansFont } from "@/components/preview/chart";
import { NextStepsSection } from "@/components/preview/NextStepsSection";
import { PatientCard } from "@/components/preview/PatientCard";
import { ScoreHistory } from "@/components/preview/ScoreHistory";

const plexSans = IBM_Plex_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--plex-sans",
});

const plexMono = IBM_Plex_Mono({
  subsets: ["latin"],
  weight: ["400", "500"],
  // Scoped override: `font-mono` inside this page resolves to Plex Mono
  // (the theme maps --font-mono → var(--font-geist-mono); re-declaring that
  // variable on <main> cascades to everything inside).
  variable: "--font-geist-mono",
});

// English display labels for the mock fixture's driver-feature slugs.
const DRIVER_LABELS: Record<string, string> = {
  age: "Age",
  smoking: "Smoking",
  hypertension: "Hypertension",
  hyperlipidemia: "Hyperlipidemia",
  family_history_cad: "Family history of CAD",
  obesity: "Obesity",
  diabetes: "Diabetes",
};

/** Compact confidence band (the printed-chart counterpart of the live RiskPanel's).
 *  Rendered only when the model reports an interval (ci fields are nullable). */
function CiBand({ risk }: { risk: RiskAssessment }) {
  if (risk.ci_lower === null || risk.ci_upper === null) {
    return (
      <p className="mt-4 text-xs text-stone-400">
        Point estimate only — this model gives no confidence interval.
      </p>
    );
  }
  const left = Math.max(0, Math.min(100, risk.ci_lower * 100));
  const right = Math.max(0, Math.min(100, risk.ci_upper * 100));
  const score = Math.max(0, Math.min(100, risk.score * 100));
  return (
    <div className="mt-4">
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
    </div>
  );
}

/** One driver: label, ruled track with an ink bar, signed mono contribution. */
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
  return (
    <li className="flex items-center gap-3 text-sm">
      <span className="w-36 shrink-0 truncate text-stone-700" title={DRIVER_LABELS[driver.feature] ?? driver.feature}>
        {DRIVER_LABELS[driver.feature] ?? driver.feature}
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
      <span className="w-14 shrink-0 text-right font-mono text-xs text-stone-400">{valueText}</span>
    </li>
  );
}

const TYPE_STAMP_LABELS: Record<EntryType, string> = {
  intake: "Intake",
  visit: "Visit",
  lab: "Lab",
  diagnostic: "Diagnostic",
};

/** The mock timeline's abnormal findings — red is a risk mark (DESIGN.md). */
const ABNORMAL_ENTRIES = new Set(["preview-entry-7"]);

function entryDate(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleString("en", { month: "short", day: "numeric" }) +
        " · " +
        date.toLocaleTimeString("en", { hour: "numeric", minute: "2-digit" });
}

export default function PatientPagePreview() {
  const present: RiskFactor[] = PREVIEW_CASE.risk_factors.filter((factor) => factor.present);
  const absent: RiskFactor[] = PREVIEW_CASE.risk_factors.filter((factor) => !factor.present);
  const drivers = [...PREVIEW_RISK.drivers].sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution),
  );
  const maxAbs =
    drivers.length > 0 ? Math.max(...drivers.map((d) => Math.abs(d.contribution))) : 0;
  const isMockModel = PREVIEW_RISK.model === "mock";
  const assessed = new Date(PREVIEW_RISK.assessed_at);
  const assessedText = Number.isNaN(assessed.getTime())
    ? PREVIEW_RISK.assessed_at
    : assessed.toLocaleString("en", {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });

  return (
    <main
      className={`min-h-dvh ${plexSans.variable} ${plexMono.variable}`}
      style={{ backgroundColor: PAPER, ...sansFont }}
    >
      <div className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-6">
        {/* Chart face-sheet band */}
        <div className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-3 border-b-2 border-stone-900 pb-4">
          <div>
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">
              MI Risk Assessment · Design preview
            </p>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight text-stone-900">
              Patient page — risk-first overhaul
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Stamp
              tone="amber"
              title="This page renders canned fixture data; it never calls the backend."
            >
              Design mock — canned data
            </Stamp>
            <Link
              href="/preview"
              className="text-sm font-medium text-stone-700 underline decoration-stone-300 underline-offset-2 transition hover:text-stone-950"
            >
              First draft
            </Link>
            <Link
              href="/"
              className="text-sm font-medium text-stone-700 underline decoration-stone-300 underline-offset-2 transition hover:text-stone-950"
            >
              Back to live app
            </Link>
          </div>
        </div>

        {/* THE HERO: the risk assessment document, full width, first */}
        <ChartSection
          label="Heart-attack risk"
          note={`Assessed ${assessedText} · Robert Marchand`}
          action={
            <Stamp
              tone={isMockModel ? "amber" : "ink"}
              title="Risk comes from the placeholder mock scorer; the real model lands later"
            >
              {isMockModel ? "Mock model" : PREVIEW_RISK.model}
            </Stamp>
          }
        >
          <div className="grid gap-8 lg:grid-cols-[minmax(220px,1fr)_2.1fr]">
            {/* Left: the number and its interval — the one red figure on the page */}
            <div>
              <span className="font-mono text-7xl font-semibold tracking-tighter text-red-700">
                {Math.round(PREVIEW_RISK.score * 100)}%
              </span>
              <p className="mt-1 max-w-[20ch] text-sm leading-snug text-stone-500">
                predicted acute-MI probability
              </p>
              {/* Signature detail: the chart's rhythm strip under the score. */}
              <div className="mt-4">
                <EcgStrip beats={3} />
              </div>
              <CiBand risk={PREVIEW_RISK} />
            </div>

            {/* Right: how the estimate got here, and what drives it */}
            <div>
              <p className="text-xs text-stone-500">
                Estimate as information arrived — the profile grows, the interval narrows.
              </p>
              <div className="mt-2">
                <ScoreHistory history={PREVIEW_RISK_HISTORY} />
              </div>
              <div className="mt-3 border-t border-stone-100 pt-3">
                <p className="text-sm font-semibold text-stone-800">What&rsquo;s driving this score</p>
                <ul className="mt-2 space-y-2">
                  {drivers.map((driver) => (
                    <DriverRow key={driver.feature} driver={driver} maxAbs={maxAbs} />
                  ))}
                </ul>
                <p className="mt-2 text-xs text-stone-400">
                  Signed log-odds contributions — the model&rsquo;s deterministic explanation.
                </p>
              </div>
            </div>
          </div>

          {/* Unknowns: surfaced, never hidden */}
          <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-stone-100 pt-4">
            <p className="text-xs text-stone-500">
              {PREVIEW_RISK.imputed_fields.length} unknown inputs widen the interval:
            </p>
            {PREVIEW_RISK.imputed_fields.map((field) => (
              <span
                key={field}
                className="rounded-[3px] border border-stone-200 bg-stone-50 px-1.5 py-0.5 font-mono text-[11px] text-stone-500"
              >
                {field}
              </span>
            ))}
          </div>
        </ChartSection>

        {/* Row: face sheet (left) + factors and their verbatim evidence (right) */}
        <div className="mt-4 grid gap-4 lg:grid-cols-3">
          <PatientCard
            profile={PREVIEW_CASE.profile}
            caseId={PREVIEW_CASE.case_id}
            factors={PREVIEW_CASE.risk_factors}
          />
          <div className="lg:col-span-2">
            <ChartSection
              label="Factors & evidence"
              note="Present factors carry verbatim provenance from the notes"
              className="h-full"
            >
              <ul className="divide-y divide-stone-100">
                {present.map((factor) => (
                  <li key={factor.key} className="py-3 first:pt-0 last:pb-0">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                      <span className="text-sm font-medium text-stone-900">{factor.label}</span>
                      {factor.value !== null && (
                        <span className="font-mono text-xs text-stone-500">{factor.value}</span>
                      )}
                    </div>
                    {factor.quote !== null && (
                      <blockquote className="mt-1.5 border-l-2 border-red-800 pl-3 text-sm italic text-stone-600">
                        &ldquo;{factor.quote}&rdquo;
                      </blockquote>
                    )}
                  </li>
                ))}
              </ul>
              {absent.length > 0 && (
                <p className="mt-4 border-t border-stone-100 pt-3 text-xs text-stone-400">
                  Not documented: {absent.map((factor) => factor.label).join(", ")}
                </p>
              )}
            </ChartSection>
          </div>
        </div>

        {/* Timeline: compact ruled rows, the profile that produced the score */}
        <div className="mt-4">
          <ChartSection
            label="Timeline"
            note="Oldest first — the profile grows as information arrives"
            action={
              <div className="flex gap-2" title="Design mock — the production page wires the existing add-entry dialog">
                <Stamp>Add visit</Stamp>
                <Stamp>Add lab</Stamp>
                <Stamp>Add diagnostic</Stamp>
              </div>
            }
          >
            <ul className="divide-y divide-stone-100">
              {PREVIEW_CASE.entries.map((entry: Entry) => (
                <li key={entry.entry_id} className="flex items-baseline gap-4 py-2.5 first:pt-0 last:pb-0">
                  <span className="w-24 shrink-0 font-mono text-[11px] text-stone-400">
                    {entryDate(entry.created_at)}
                  </span>
                  <span className="w-20 shrink-0">
                    <Stamp tone="ink">{TYPE_STAMP_LABELS[entry.type]}</Stamp>
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="flex flex-wrap items-baseline gap-2">
                      <span className="text-sm font-medium text-stone-800">{entry.title}</span>
                      {ABNORMAL_ENTRIES.has(entry.entry_id) && (
                        <Stamp tone="red">Abnormal</Stamp>
                      )}
                    </span>
                    <span className="mt-0.5 block truncate text-xs text-stone-400">
                      {entry.content}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </ChartSection>
        </div>

        {/* Guideline-based next steps */}
        <div className="mt-4">
          <NextStepsSection steps={PREVIEW_NEXT_STEPS} factors={PREVIEW_CASE.risk_factors} />
        </div>

        <p className="mt-6 border-t border-stone-200 pt-3 text-xs text-stone-400">
          Design mock — static fixture (lib/preview-data.ts); the production page wires
          lib/api.ts and lib/i18n. The score-history chart is a proposed extension: every
          assessment is already stored (risk_assessments), only the endpoint is missing.
        </p>
      </div>
    </main>
  );
}
