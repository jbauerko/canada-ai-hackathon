"use client";

/**
 * Single-page patient profile, printed-chart edition (DESIGN.md,
 * components/chart.tsx). The risk document leads — the score is the story —
 * with each trained model's panel side by side when several have scored the
 * patient, then the add-information action, the snapshot of the moment the
 * time slider is on, the patient face sheet beside the timeline that
 * produced the score, and guideline context last. The AppShell keeps the
 * patient sidebar (searchable saved-patient list, GET /patients, with a
 * delete action) permanently beside the content: selecting a patient loads
 * their profile, "New patient" returns to the intake form.
 *
 * Patients with a time-resolved record can be scrubbed through their first
 * hours (useTimeScrub + the pinned TimeSlider): away from the latest moment
 * the risk panels follow the slider instead of the full-window score.
 *
 * Falls back to the in-file mock adapter when the backend is unreachable
 * (see lib/api.ts). The UI locale is driven by the LocaleProvider
 * (lib/i18n); when a non-English locale is active, clinical content is
 * translated via POST /translate — canonical English renders until the
 * swap.
 *
 * The open case is persisted to localStorage — no GET on reload: the
 * sidebar picks a patient with GET /cases/{id}, and create/add refresh the
 * stored copy; a page refresh restores it. The store follows the same
 * useSyncExternalStore pattern as the locale store in lib/i18n.
 */

import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { addEntry, createCase, getCase, isMockAdapter, ApiError } from "@/lib/api";
import type { AddEntryRequest, CreateCaseRequest, PatientCase } from "@/lib/types";
import { AddEntrySection } from "@/components/AddEntrySection";
import { AppShell } from "@/components/AppShell";
import { GuidancePanel } from "@/components/GuidancePanel";
import { IntakeForm } from "@/components/IntakeForm";
import { PatientFaceCard } from "@/components/PatientFaceCard";
import { PatientSidebar } from "@/components/PatientSidebar";
import { RiskPanel } from "@/components/RiskPanel";
import { SnapshotPanel } from "@/components/SnapshotPanel";
import { TimeSlider } from "@/components/TimeSlider";
import { Timeline } from "@/components/Timeline";
import { useI18n, type Translator } from "@/lib/i18n";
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
  const { locale, t } = useI18n();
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
      // The open profile exists only in this browser (backend was
      // unreachable when it was created); switching away loses it.
      if (caseData && mockMode && caseData.case_id !== caseId) {
        if (!window.confirm(t("switchMockConfirm"))) return;
      }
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
    [caseData, mockMode, t],
  );

  /** Stable, so the sidebar's list effect does not refetch on every render. */
  const handleListed = useCallback(() => setMockMode(isMockAdapter()), []);

  /** Back to the intake form. Saved patients live in the database, so nothing is lost; only mock-adapter
   *  data (backend unreachable) exists nowhere else and warrants a confirmation. */
  const handleNewPatient = useCallback(() => {
    if (mockMode && caseData && !window.confirm(t("newPatientConfirm"))) return;
    setOverride({ value: null });
    setError(null);
    setMockMode(false);
  }, [mockMode, caseData, t]);

  /** A patient was deleted from the sidebar: clear the profile if it was the open one. */
  const handleDeleted = useCallback(
    (caseId: string) => {
      if (caseData?.case_id === caseId) {
        setOverride({ value: null });
        setError(null);
        setMockMode(false);
      }
    },
    [caseData],
  );

  const sidebar = useCallback(
    (close: () => void) => (
      <PatientSidebar
        activeCaseId={caseData?.case_id ?? null}
        onSelect={handleSelect}
        selectBusy={selectBusy}
        onNewPatient={handleNewPatient}
        onListed={handleListed}
        onDeleted={handleDeleted}
        onNavigated={close}
        mockMode={mockMode}
      />
    ),
    [caseData, handleSelect, selectBusy, handleNewPatient, handleListed, handleDeleted, mockMode],
  );

  return (
    <AppShell sidebar={sidebar}>
      {error && (
        <div className="mb-6 flex items-start justify-between gap-4 rounded-md border border-red-200 bg-red-50 p-4">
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
        <p className="py-24 text-center text-sm text-stone-400">{t("loadingProfile")}</p>
      ) : !caseData ? (
        <IntakeForm onSubmit={handleCreate} busy={intakeBusy} />
      ) : (
        <div className="space-y-4">
          {/* The risk assessment leads — the score is the story. Trained models with stored
              predictions each get a panel, side by side; while scrubbing, the panels follow
              the slider's moment instead of the full window. */}
          {modelRisks && modelRisks.length > 1 ? (
            <div className="grid gap-4 md:grid-cols-2">
              {modelRisks.map((risk) => (
                <RiskPanel key={risk.model} risk={risk} />
              ))}
            </div>
          ) : singleRisk ? (
            <RiskPanel risk={singleRisk} />
          ) : (
            <div className="rounded-md border border-stone-200 bg-white p-6 text-sm text-stone-500">
              {t("noRiskYet")}
            </div>
          )}

          {/* Add information grows the timeline and refreshes the score. */}
          <AddEntrySection
            onAdd={handleAdd}
            busy={addBusy}
            intakeContent={
              caseData.entries.find((entry) => entry.type === "intake")?.content ?? ""
            }
          />

          {/* The patient as of the moment the slider (pinned at the bottom of the screen) is on. */}
          <SnapshotPanel scrub={scrub} />

          {/* Face sheet beside the timeline that produced the score. */}
          <div className="grid gap-4 lg:grid-cols-3">
            <PatientFaceCard
              profile={caseData.profile}
              caseId={caseData.case_id}
              factors={caseData.risk_factors}
              translations={translations}
            />
            <div className="lg:col-span-2">
              <Timeline entries={caseData.entries} translations={translations} />
            </div>
          </div>

          {/* Guideline context refetches after each new entry re-assessment:
              entries count and assessment timestamp both key the refresh. */}
          <GuidancePanel
            caseId={caseData.case_id}
            refreshToken={`${caseData.entries.length}:${caseData.risk?.assessed_at ?? ""}`}
          />

          {/* Last child, so the sticky bar rests at the end of the page and floats above it while scrolling. */}
          <TimeSlider scrub={scrub} />
        </div>
      )}
    </AppShell>
  );
}
