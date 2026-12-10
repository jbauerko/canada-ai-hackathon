"use client";

/**
 * Single-page patient profile: an explainable heart-attack risk system.
 * On intake the profile highlights risk factors; adding new information
 * (visit / lab / diagnostic) grows the timeline and refreshes the risk
 * assessment. Falls back to the in-file mock adapter when the backend
 * is unreachable (see lib/api.ts). The UI locale is driven by the
 * LocaleProvider (lib/i18n); when a non-English locale is active,
 * clinical content (entry contents, factor values) is translated via
 * POST /translate — canonical English renders until the swap.
 */

import { useCallback, useState } from "react";
import { addEntry, createCase, isMockAdapter, ApiError } from "@/lib/api";
import type { AddEntryRequest, CreateCaseRequest, PatientCase } from "@/lib/types";
import { AddEntrySection } from "@/components/AddEntrySection";
import { IntakeForm } from "@/components/IntakeForm";
import { PatientHeader } from "@/components/PatientHeader";
import { RiskFactorPanel } from "@/components/RiskFactorPanel";
import { RiskPanel } from "@/components/RiskPanel";
import { Timeline } from "@/components/Timeline";
import { LOCALES, languageNames, useI18n, type Translator } from "@/lib/i18n";
import { useTranslations } from "@/lib/i18n/translations";

/** Map an ApiError status to a localized message; other Errors keep
 *  their own message; unmapped statuses fall back to the server detail. */
function messageFrom(err: unknown, t: Translator): string {
  if (err instanceof ApiError) {
    switch (err.status) {
      case 404:
        return t("error404");
      case 422:
        return t("error422");
      case 413:
        return t("error413");
      case 502:
        return t("error502");
      case 503:
        return t("error503");
      case -1:
        return t("errorUnreachable");
      default:
        return err.message;
    }
  }
  return err instanceof Error ? err.message : t("errorGeneric");
}

export default function Home() {
  const { locale, setLocale, t } = useI18n();
  const [caseData, setCaseData] = useState<PatientCase | null>(null);
  const [intakeBusy, setIntakeBusy] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mockMode, setMockMode] = useState(false);

  /** Source-text → translated-text for clinical content in the active locale. */
  const translations = useTranslations(caseData, locale);

  const handleCreate = useCallback(
    async (request: CreateCaseRequest) => {
      setIntakeBusy(true);
      setError(null);
      try {
        const result = await createCase(request);
        setCaseData(result);
        setMockMode(isMockAdapter());
      } catch (err) {
        setError(messageFrom(err, t));
      } finally {
        setIntakeBusy(false);
      }
    },
    [t],
  );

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
        setError(messageFrom(err, t));
      } finally {
        setAddBusy(false);
      }
    },
    [caseData, t],
  );

  return (
    <main className="mx-auto min-h-dvh w-full max-w-5xl px-4 py-8 sm:px-6">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-teal-700">
            {t("eyebrow")}
          </p>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">{t("appTitle")}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {mockMode && (
            <span
              className="rounded-full border border-amber-300 bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800"
              title={t("mockBadgeTitle")}
            >
              {t("mockBadge")}
            </span>
          )}
          <select
            value={locale}
            onChange={(e) => setLocale(e.target.value as (typeof LOCALES)[number])}
            aria-label={t("languageLabel")}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20"
          >
            {LOCALES.map((option) => (
              <option key={option} value={option}>
                {languageNames[option]}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && (
        <div className="mb-6 flex items-start justify-between gap-4 rounded-xl border border-red-200 bg-red-50 p-4">
          <p className="text-sm text-red-700">{error}</p>
          <button
            type="button"
            onClick={() => setError(null)}
            className="text-sm font-medium text-red-500 hover:text-red-700"
          >
            {t("dismiss")}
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
              <RiskFactorPanel factors={caseData.risk_factors} translations={translations} />
            </div>
            <div className="lg:col-span-2">
              {caseData.risk ? (
                <RiskPanel risk={caseData.risk} />
              ) : (
                <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-sm">
                  {t("noRiskYet")}
                </div>
              )}
            </div>
          </div>

          <Timeline entries={caseData.entries} translations={translations} />
          <AddEntrySection onAdd={handleAdd} busy={addBusy} />
        </div>
      )}
    </main>
  );
}
