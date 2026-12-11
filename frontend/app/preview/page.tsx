"use client";

/**
 * DESIGN PREVIEW (/preview) — the proposed frontend rebuild, mock data only.
 *
 * Direction: "the printed chart" (frontend/DESIGN.md) — warm paper, ink
 * chrome, IBM Plex, ECG red only for risk marks. Everything renders from
 * the canned fixture in lib/preview-data.ts; the page never calls the
 * backend, so the design is reviewable offline. English-only by design;
 * TODO(i18n) — the production rebuild wires the lib/i18n system back in.
 *
 * Typography is scoped to this page: IBM Plex Sans on the container, and
 * IBM Plex Mono by overriding the theme's --font-geist-mono variable for
 * this subtree, so the built-in `font-mono` utility renders Plex Mono here
 * without touching the root layout the live pages share. The root layout's
 * Geist variables are re-declared on <main>, not modified.
 *
 * After sign-off this layout replaces app/page.tsx and switches from the
 * fixture to the real API client (lib/api.ts), which already mirrors
 * docs/api-contract.md and falls back to its own mock adapter when the
 * backend is unreachable.
 */

import { useCallback, useState } from "react";
import Link from "next/link";
import { IBM_Plex_Mono, IBM_Plex_Sans } from "next/font/google";
import type { AddEntryRequest, Entry } from "@/lib/types";
import { PREVIEW_CASE, PREVIEW_NEXT_STEPS, PREVIEW_RISK } from "@/lib/preview-data";
import { PAPER, sansFont, Stamp } from "@/components/preview/chart";
import { NextStepsSection } from "@/components/preview/NextStepsSection";
import { PatientCard } from "@/components/preview/PatientCard";
import { ResourcesSection } from "@/components/preview/ResourcesSection";
import { RiskScorePanel } from "@/components/preview/RiskScorePanel";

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

export default function PreviewPage() {
  // Local state only: adding a resource appends optimistically so the flow
  // is reviewable. No extraction/re-scoring happens (the fixture is static).
  const [entries, setEntries] = useState<Entry[]>(PREVIEW_CASE.entries);

  const handleAdd = useCallback((request: AddEntryRequest) => {
    setEntries((current) => [
      ...current,
      {
        entry_id: `preview-added-${current.length}`,
        type: request.type,
        title: request.title,
        content: request.content,
        created_at: new Date().toISOString(),
        language: "en",
      },
    ]);
  }, []);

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
              Patient profile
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
              href="/"
              className="text-sm font-medium text-stone-700 underline decoration-stone-300 underline-offset-2 transition hover:text-stone-950"
            >
              Back to live app
            </Link>
          </div>
        </div>

        <div className="space-y-4">
          {/* Row 1: patient face sheet (left) + risk document (right) */}
          <div className="grid gap-4 lg:grid-cols-3">
            <PatientCard
              profile={PREVIEW_CASE.profile}
              caseId={PREVIEW_CASE.case_id}
              factors={PREVIEW_CASE.risk_factors}
            />
            <div className="lg:col-span-2">
              <RiskScorePanel risk={PREVIEW_RISK} factors={PREVIEW_CASE.risk_factors} />
            </div>
          </div>

          {/* Row 2: patient resources + add-resource (prefilled per patient) */}
          <ResourcesSection
            entries={entries}
            profile={PREVIEW_CASE.profile}
            onAdd={handleAdd}
          />

          {/* Row 3: guideline-based next steps (Canadian clinical guidelines) */}
          <NextStepsSection steps={PREVIEW_NEXT_STEPS} factors={PREVIEW_CASE.risk_factors} />
        </div>
      </div>
    </main>
  );
}
