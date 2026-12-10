"use client";

/**
 * Risk assessment panel: score, confidence-interval band, top drivers with
 * signed contributions, imputed-fields note, and the model badge
 * ("MOCK MODEL" until the real Stage 1 artifact lands).
 */

import type { Driver, RiskAssessment } from "@/lib/types";
import { SectionCard, formatPercent, formatTimestamp } from "./ui";

function CiBand({ risk }: { risk: RiskAssessment }) {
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
          title={`Point estimate ${formatPercent(risk.score)}`}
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
        95% confidence interval {formatPercent(risk.ci_lower)}–{formatPercent(risk.ci_upper)} ·
        point estimate marked
      </p>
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
  return (
    <li className="flex items-center gap-3 text-sm">
      <span className="w-32 shrink-0 truncate text-slate-700" title={driver.feature}>
        {driver.feature}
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
      <span className="w-14 shrink-0 text-right text-xs text-slate-400">{valueText}</span>
    </li>
  );
}

export function RiskPanel({ risk }: { risk: RiskAssessment }) {
  const drivers = [...risk.drivers].sort(
    (a, b) => Math.abs(b.contribution) - Math.abs(a.contribution),
  );
  const maxAbs = drivers.length > 0 ? Math.max(...drivers.map((d) => Math.abs(d.contribution))) : 0;
  const isMockModel = risk.model === "mock";

  return (
    <SectionCard
      title="Risk assessment"
      subtitle={`Assessed ${formatTimestamp(risk.assessed_at)}`}
      action={
        <span
          className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${
            isMockModel
              ? "border-amber-300 bg-amber-100 text-amber-800"
              : "border-slate-300 bg-slate-100 text-slate-600"
          }`}
          title={
            isMockModel
              ? "Risk comes from the placeholder mock scorer; the real model lands later"
              : `Model: ${risk.model}`
          }
        >
          {isMockModel ? "MOCK MODEL" : risk.model}
        </span>
      }
      className="h-full"
    >
      <div className="flex items-baseline gap-2">
        <span className="text-4xl font-bold tracking-tight text-teal-700">
          {formatPercent(risk.score)}
        </span>
        <span className="text-sm text-slate-500">predicted acute-MI probability</span>
      </div>

      <CiBand risk={risk} />

      <div className="mt-6">
        <h3 className="mb-2 text-sm font-semibold text-slate-900">Top drivers</h3>
        <ul className="space-y-2">
          {drivers.map((driver) => (
            <DriverRow key={driver.feature} driver={driver} maxAbs={maxAbs} />
          ))}
        </ul>
        <p className="mt-2 text-xs text-slate-400">
          Signed log-odds contributions · positive raises risk
        </p>
      </div>

      {risk.imputed_fields.length > 0 && (
        <p className="mt-4 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
          Based on {risk.imputed_fields.length} unknown{" "}
          {risk.imputed_fields.length === 1 ? "input" : "inputs"} (widens the interval):{" "}
          <span className="font-mono">{risk.imputed_fields.join(", ")}</span>
        </p>
      )}
    </SectionCard>
  );
}
