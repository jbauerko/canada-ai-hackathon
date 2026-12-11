"use client";

/**
 * Single-page patient profile: an explainable heart-attack risk system.
 * With no patient open, the start screen offers a saved patient (searchable list) or a new one.
 * On intake the profile highlights risk factors; adding new information
 * (visit / lab / diagnostic) grows the timeline and refreshes the risk
 * assessment. Falls back to the in-file mock adapter when the backend
 * is unreachable (see lib/api.ts). The UI locale is driven by the
 * LocaleProvider (lib/i18n); when a non-English locale is active,
 * clinical content (entry contents, factor values) is translated via
 * POST /translate — canonical English renders until the swap.
 *
 * The active case is persisted to localStorage — no DB, no GET on reload:
 * create/add refresh the stored copy, a page refresh restores it, and
 * "New patient" clears it to start over. The store follows the same
 * useSyncExternalStore pattern as the locale store in lib/i18n.
 */

import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { addEntry, createCase, getCase, isMockAdapter, ApiError } from "@/lib/api";
import type { AddEntryRequest, CreateCaseRequest, PatientCase } from "@/lib/types";
import { AddEntrySection } from "@/components/AddEntrySection";
import { GuidancePanel } from "@/components/GuidancePanel";
import { PatientHeader } from "@/components/PatientHeader";
import { PatientStart } from "@/components/PatientStart";
import { RiskFactorPanel } from "@/components/RiskFactorPanel";
import { RiskPanel } from "@/components/RiskPanel";
import { SnapshotPanel } from "@/components/SnapshotPanel";
import { TimeSlider } from "@/components/TimeSlider";
import { Timeline } from "@/components/Timeline";
import { LOCALES, languageNames, useI18n, type Translator } from "@/lib/i18n";
import { useTranslations } from "@/lib/i18n/translations";
import { risksAt, useTimeScrub } from "@/lib/useTimeScrub";

// --- Patient-case store (module-level external store) -------------------------
// localStorage is client-only external state, read through
// useSyncExternalStore: the server renders a neutral snapshot, and the real
// client value takes over right after hydration — no setState-in-effect, no
// hydration mismatch.

const CASE_STORAGE_KEY = "patient-case-v1";

/** Notifies the store when another tab changes the key. */
function subscribeToStorage(callback: () => void): () => void {
  window.addEventListener("storage", callback);
  return () => window.removeEventListener("storage", callback);
}

function parseStoredCase(raw: string | null): PatientCase | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as PatientCase;
    if (parsed && typeof parsed.case_id === "string" && Array.isArray(parsed.entries)) {
      return parsed;
    }
    return null;
  } catch {
    return null;
  }
}

let storedCaseCache: { raw: string | null; value: PatientCase | null } | null = null;

/** Client snapshot, cached per raw string so the object reference stays stable. */
function getStoredCase(): PatientCase | null {
  const raw = window.localStorage.getItem(CASE_STORAGE_KEY);
  if (!storedCaseCache || storedCaseCache.raw !== raw) {
    storedCaseCache = { raw, value: parseStoredCase(raw) };
  }
  return storedCaseCache.value;
}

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
  // True after hydration (server renders false); gates the loading placeholder.
  const hydrated = useSyncExternalStore(
    subscribeToStorage,
    () => true,
    () => false,
  );
  // The case persisted in localStorage, or null.
  const storedCase = useSyncExternalStore(
    subscribeToStorage,
    getStoredCase,
    () => null,
  );
  // In-memory override set by create/add/clear; null = fall back to storage.
  const [override, setOverride] = useState<{ value: PatientCase | null } | null>(null);

  const caseData = override ? override.value : storedCase;
  // Scrubbing through the first hours after presentation, for patients that have a time-resolved record. Away from
  // the latest moment the risk panels show each model's prediction at the slider's hour instead of the full-window one.
  const scrub = useTimeScrub(caseData?.case_id ?? null);
  const scrubbedRisks =
    scrub.available && !scrub.isLatest && scrub.snapshot ? risksAt(scrub.snapshot) : [];
  const modelRisks = scrubbedRisks.length > 0 ? scrubbedRisks : caseData?.model_risks;
  const singleRisk = scrubbedRisks[0] ?? caseData?.risk;
  const [intakeBusy, setIntakeBusy] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [selectBusy, setSelectBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mockMode, setMockMode] = useState(false);

  /** Source-text → translated-text for clinical content in the active locale. */
  const translations = useTranslations(caseData, locale);

  // Persist the effective case on every change (and clear it on "New patient").
  useEffect(() => {
    if (!hydrated) return;
    try {
      if (caseData) {
        window.localStorage.setItem(CASE_STORAGE_KEY, JSON.stringify(caseData));
      } else {
        window.localStorage.removeItem(CASE_STORAGE_KEY);
      }
    } catch {
      // Storage full or blocked: the demo keeps working without persistence.
    }
  }, [caseData, hydrated]);

  const handleCreate = useCallback(
    async (request: CreateCaseRequest): Promise<boolean> => {
      setIntakeBusy(true);
      setError(null);
      try {
        const result = await createCase(request);
        setOverride({ value: result });
        setMockMode(isMockAdapter());
        return true;
      } catch (err) {
        setError(messageFrom(err, t));
        return false;
      } finally {
        setIntakeBusy(false);
      }
    },
    [t],
  );

  const handleAdd = useCallback(
    async (request: AddEntryRequest): Promise<boolean> => {
      if (!caseData) return false;
      setAddBusy(true);
      setError(null);
      try {
        const result = await addEntry(caseData.case_id, request);
        setOverride({ value: result });
        setMockMode(isMockAdapter());
        return true;
      } catch (err) {
        setError(messageFrom(err, t));
        return false;
      } finally {
        setAddBusy(false);
      }
    },
    [caseData, t],
  );

  const handleSelect = useCallback(
    async (caseId: string) => {
      setSelectBusy(true);
      setError(null);
      try {
        const result = await getCase(caseId);
        setOverride({ value: result });
        setMockMode(isMockAdapter());
      } catch (err) {
        setError(messageFrom(err, t));
      } finally {
        setSelectBusy(false);
      }
    },
    [t],
  );

  /** Stable, so the picker's list effect does not refetch on every render. */
  const handleListed = useCallback(() => setMockMode(isMockAdapter()), []);

  /** Back to the start screen. Saved patients live in the database, so nothing is lost; only mock-adapter
   *  data (backend unreachable) exists nowhere else and warrants a confirmation. */
  const handleSwitchPatient = useCallback(() => {
    if (mockMode && !window.confirm(t("newPatientConfirm"))) return;
    setOverride({ value: null });
    setError(null);
    setMockMode(false);
  }, [mockMode, t]);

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
          {hydrated && caseData && (
            <button
              type="button"
              onClick={handleSwitchPatient}
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100"
            >
              {t("switchPatient")}
            </button>
          )}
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

      {!hydrated ? (
        <p className="py-24 text-center text-sm text-slate-400">{t("loadingProfile")}</p>
      ) : !caseData ? (
        <PatientStart
          onCreate={handleCreate}
          createBusy={intakeBusy}
          onSelect={handleSelect}
          selectBusy={selectBusy}
          onListed={handleListed}
        />
      ) : (
        <div className="space-y-6">
          <PatientHeader profile={caseData.profile} caseId={caseData.case_id} />

          {/* Add information sits on top: the action opens a modal dialog and
            the new entry refreshes the panels below. */}
          <AddEntrySection onAdd={handleAdd} busy={addBusy} />

          {/* The patient as of the moment the slider (pinned at the bottom of the screen) is on. */}
          <SnapshotPanel scrub={scrub} />

          {(modelRisks?.length ?? 0) > 1 ? (
            // Several trained models: factors on top, then each model's risk side by side with the same layout.
            <>
              <RiskFactorPanel factors={caseData.risk_factors} translations={translations} />
              <div className="grid gap-6 md:grid-cols-2">
                {modelRisks!.map((risk) => (
                  <RiskPanel key={risk.model} risk={risk} />
                ))}
              </div>
            </>
          ) : (
            <div className="grid gap-6 lg:grid-cols-5">
              <div className="lg:col-span-2">
                <RiskFactorPanel factors={caseData.risk_factors} translations={translations} />
              </div>
              <div className="lg:col-span-3">
                {singleRisk ? (
                  <RiskPanel risk={singleRisk} />
                ) : (
                  <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-sm">
                    {t("noRiskYet")}
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Guideline context refetches after each new entry re-assessment:
              entries count and assessment timestamp both key the refresh. */}
          <GuidancePanel
            caseId={caseData.case_id}
            refreshToken={`${caseData.entries.length}:${caseData.risk?.assessed_at ?? ""}`}
          />

          <Timeline entries={caseData.entries} translations={translations} />

          {/* Last child, so the sticky bar rests at the end of the page and floats above it while scrolling. */}
          <TimeSlider scrub={scrub} />
        </div>
      )}
    </main>
  );
}
