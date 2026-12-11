"use client";

/**
 * DESIGN MOCK (/preview): patient identity as a chart "face sheet" — name,
 * demographics and case id as the first document in the chart, followed by
 * the risk-factor summary. Present factors carry a red dot (a risk mark);
 * absent ones fold into one muted line.
 *
 * English-only by design; the /preview mock intentionally skips lib/i18n.
 */

import type { PatientProfile, RiskFactor } from "@/lib/types";
import { ChartSection } from "./chart";

// TODO(i18n): "Unnamed patient", "years", "Male"/"Female", the factor-count
// summary and the "Not documented" line all need i18n keys in production.
export function PatientCard({
  profile,
  caseId,
  factors,
}: {
  profile: PatientProfile;
  caseId: string;
  factors: RiskFactor[];
}) {
  const present = factors.filter((factor) => factor.present);
  const absent = factors.filter((factor) => !factor.present);

  const agePart = profile.age !== null ? `${profile.age} years` : null;
  const sexPart =
    profile.sex === "male" ? "Male" : profile.sex === "female" ? "Female" : null;
  const demographics = [agePart, sexPart].filter(Boolean).join(" · ") || "Age and sex unknown";

  return (
    <ChartSection label="Patient" className="h-full">
      <div>
        <h3 className="text-xl font-semibold text-stone-900">
          {profile.name ?? "Unnamed patient"}
        </h3>
        <p className="mt-1 font-mono text-xs text-stone-500">
          {demographics} · {caseId}
        </p>
      </div>

      <div className="mt-5 border-t border-stone-100 pt-4">
        <p className="text-xs text-stone-500">
          <span className="font-semibold text-stone-700">
            {present.length} of {factors.length}
          </span>{" "}
          factors
        </p>
        {/* Each factor row discloses its verbatim provenance on click —
            evidence is discoverable, not thrown at the reader. */}
        <ul className="divide-y divide-stone-100">
          {present.map((factor) => (
            <li key={factor.key}>
              <details className="group">
                <summary className="flex cursor-pointer list-none items-baseline gap-2.5 py-2 [&::-webkit-details-marker]:hidden">
                  {/* A risk mark, not decoration: red flags this factor. */}
                  <span
                    className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-red-700"
                    aria-hidden="true"
                  />
                  <p className="min-w-0 flex-1 text-sm text-stone-800">
                    {factor.label}
                    {factor.value !== null && (
                      <span className="ml-1.5 text-xs text-stone-500">{factor.value}</span>
                    )}
                  </p>
                  {factor.quote !== null && (
                    <span
                      className="shrink-0 text-[10px] text-stone-300 transition-transform group-open:rotate-90"
                      aria-hidden="true"
                    >
                      ▸
                    </span>
                  )}
                </summary>
                {factor.quote !== null && (
                  <blockquote className="mb-2 border-l-2 border-red-800 pl-3 text-sm italic text-stone-600">
                    &ldquo;{factor.quote}&rdquo;
                  </blockquote>
                )}
              </details>
            </li>
          ))}
        </ul>
        {absent.length > 0 && (
          <p className="mt-4 text-xs text-stone-400">
            Not documented: {absent.map((factor) => factor.label).join(", ")}
          </p>
        )}
      </div>
    </ChartSection>
  );
}
