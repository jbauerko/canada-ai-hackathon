"use client";

/**
 * Risk factor chips. Present factors are highlighted with the accent color;
 * absent ones are muted. Hovering or clicking a highlighted factor reveals its
 * verbatim evidence quote (provenance) from the clinical notes.
 */

import { useState } from "react";
import type { RiskFactor } from "@/lib/types";
import { SectionCard } from "./ui";

export function RiskFactorPanel({ factors }: { factors: RiskFactor[] }) {
  const [selected, setSelected] = useState<string | null>(null);
  const present = factors.filter((f) => f.present);
  const absent = factors.filter((f) => !f.present);
  const selectedFactor = present.find((f) => f.key === selected) ?? null;

  return (
    <SectionCard
      title="Risk factors"
      subtitle={`${present.length} present · ${absent.length} not found`}
    >
      <div className="flex flex-wrap gap-2">
        {factors.map((factor) =>
          factor.present ? (
            <button
              key={factor.key}
              type="button"
              onClick={() => setSelected(selected === factor.key ? null : factor.key)}
              title={factor.quote ?? undefined}
              className={`rounded-full border px-3 py-1.5 text-sm font-medium transition ${
                selected === factor.key
                  ? "border-teal-700 bg-teal-700 text-white"
                  : "border-teal-300 bg-teal-50 text-teal-800 hover:border-teal-600 hover:bg-teal-100"
              }`}
            >
              {factor.label}
            </button>
          ) : (
            <span
              key={factor.key}
              className="cursor-default rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-400"
              title="No evidence of this factor was found in the patient's information"
            >
              {factor.label}
            </span>
          ),
        )}
      </div>
      {selectedFactor && (
        <figure className="mt-4 rounded-xl border border-teal-200 bg-teal-50/60 p-4">
          <div className="mb-1.5 flex items-center justify-between gap-3">
            <span className="text-sm font-semibold text-teal-900">{selectedFactor.label}</span>
            {selectedFactor.value && (
              <span className="text-xs text-teal-700">{selectedFactor.value}</span>
            )}
          </div>
          <blockquote className="text-sm italic text-slate-700">
            &ldquo;{selectedFactor.quote}&rdquo;
          </blockquote>
          <figcaption className="mt-2 text-xs text-slate-500">
            Verbatim evidence extracted from the patient&apos;s notes
          </figcaption>
        </figure>
      )}
    </SectionCard>
  );
}
