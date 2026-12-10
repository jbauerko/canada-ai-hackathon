"use client";

/**
 * Single-page patient profile: an explainable heart-attack risk system.
 * On intake the profile highlights risk factors; adding new information
 * (visit / lab / diagnostic) grows the timeline and refreshes the risk
 * assessment. Falls back to the in-file mock adapter when the backend
 * is unreachable (see lib/api.ts).
 */

import { useCallback, useState } from "react";
import { addEntry, createCase, isMockAdapter } from "@/lib/api";
import type { AddEntryRequest, CreateCaseRequest, PatientCase } from "@/lib/types";
import { AddEntrySection } from "@/components/AddEntrySection";
import { IntakeForm } from "@/components/IntakeForm";
import { PatientHeader } from "@/components/PatientHeader";
import { RiskFactorPanel } from "@/components/RiskFactorPanel";
import { RiskPanel } from "@/components/RiskPanel";
import { Timeline } from "@/components/Timeline";

function messageFrom(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong. Please try again.";
}

export default function Home() {
  const [caseData, setCaseData] = useState<PatientCase | null>(null);
  const [intakeBusy, setIntakeBusy] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mockMode, setMockMode] = useState(false);

  const handleCreate = useCallback(async (request: CreateCaseRequest) => {
    setIntakeBusy(true);
    setError(null);
    try {
      const result = await createCase(request);
      setCaseData(result);
      setMockMode(isMockAdapter());
    } catch (err) {
      setError(messageFrom(err));
    } finally {
      setIntakeBusy(false);
    }
  }, []);

  const handleAdd = useCallback(
    async (request: AddEntryRequest) => {
      if (!caseData) return;
      setAddBusy(true);
      setError(null);
      try {
        const result = await addEntry(caseData.case_id, request);
        setCaseData(result);
        setMockMode(isMockAdapter());
      } catch (err) {
        setError(messageFrom(err));
      } finally {
        setAddBusy(false);
      }
    },
    [caseData],
  );

  return (
    <main className="mx-auto min-h-dvh w-full max-w-5xl px-4 py-8 sm:px-6">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-teal-700">
            Cardiovascular Risk
          </p>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">
            Patient Profile &amp; Risk Explorer
          </h1>
        </div>
        {mockMode && (
          <span
            className="rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800"
            title="The backend at the configured API base was unreachable, so in-file mock data is being served"
          >
            Backend unreachable — showing mock data
          </span>
        )}
      </div>

      {error && (
        <div className="mb-6 flex items-start justify-between gap-4 rounded-xl border border-red-200 bg-red-50 p-4">
          <p className="text-sm text-red-700">{error}</p>
          <button
            type="button"
            onClick={() => setError(null)}
            className="text-sm font-medium text-red-500 hover:text-red-700"
          >
            Dismiss
          </button>
        </div>
      )}

      {!caseData ? (
        <IntakeForm onSubmit={handleCreate} busy={intakeBusy} />
      ) : (
        <div className="space-y-6">
          <PatientHeader profile={caseData.profile} caseId={caseData.case_id} />

          <div className="grid gap-6 lg:grid-cols-5">
            <div className="lg:col-span-3">
              <RiskFactorPanel factors={caseData.risk_factors} />
            </div>
            <div className="lg:col-span-2">
              {caseData.risk ? (
                <RiskPanel risk={caseData.risk} />
              ) : (
                <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-sm">
                  No risk assessment yet.
                </div>
              )}
            </div>
          </div>

          <Timeline entries={caseData.entries} />
          <AddEntrySection onAdd={handleAdd} busy={addBusy} />
        </div>
      )}
    </main>
  );
}
