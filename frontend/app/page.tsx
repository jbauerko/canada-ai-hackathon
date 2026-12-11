"use client";

/**
 * Single-page patient profile, printed-chart edition (DESIGN.md,
 * components/chart.tsx). The risk document leads — the score is the story —
 * with each trained model's panel side by side when several have scored the
 * patient, then the add-information action, the snapshot of the moment the
 * time slider is on, the patient face sheet beside the timeline that
 * produced the score, and guideline context last. The AppShell keeps the
 * patient sidebar (searchable saved-patient list, GET /patients)
 * permanently beside the content: selecting a patient loads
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
 * The selected chart stays in memory for this page session.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { addEntry, createCase, getCase, isMockAdapter, retryScore, ApiError } from "@/lib/api";
import { recordSpan } from "@/lib/elapsedTime";
import type { AddEntryRequest, CreateCaseRequest, Guidance, PatientCase, TriageAssessmentInput } from "@/lib/types";
import { AddEntrySection } from "@/components/AddEntrySection";
import { AppShell } from "@/components/AppShell";
import { GuidancePanel } from "@/components/GuidancePanel";
import { NextStepsPanel } from "@/components/NextStepsPanel";
import { IntakeForm } from "@/components/IntakeForm";
import { PatientSidebar } from "@/components/PatientSidebar";
import { PatientExport } from "@/components/PatientExport";
import { PatientSummaryBar } from "@/components/PatientSummaryBar";
import { usePatientBrief } from "@/lib/usePatientBrief";
import { PatientTimeSlider } from "@/components/PatientTimeSlider";
import { RiskPanel } from "@/components/RiskPanel";
import { ReviewControls } from "@/components/ReviewControls";
import { ReviewedEvidence } from "@/components/ReviewedEvidence";
import { useScoreStatus } from "@/lib/useScoreStatus";
import { latestAdmitted } from "@/lib/occupancy";
import { SnapshotData } from "@/components/SnapshotPanel";
import { RiskTrend } from "@/components/RiskTrend";
import { noteHour } from "@/lib/riskTrend";
import { OutcomeReveal } from "@/components/OutcomeReveal";
import { Disclosure } from "@/components/chart";
import { TimeSlider } from "@/components/TimeSlider";
import { Timeline } from "@/components/Timeline";
import { useI18n, type Translator } from "@/lib/i18n";
import { useTranslations } from "@/lib/i18n/translations";
import { risksAt, useTimeScrub } from "@/lib/useTimeScrub";
import { useSimulationClock } from "@/lib/useSimulationClock";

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

function BlankPatientBoard({ status }: { status: string }) {
  return (
    <div className="flex flex-1 flex-col gap-4">
      <div role="status" className="rounded-md border border-stone-200 bg-white px-4 py-2 text-sm text-stone-600">
        {status}
      </div>
      <div aria-hidden="true" className="grid flex-1 gap-4 opacity-60 lg:grid-cols-3">
        {[0, 1, 2].map((column) => (
          <div key={column} className="min-h-24 space-y-3 rounded-md border border-stone-200 bg-white p-5">
            <div className="h-2 w-20 rounded-sm bg-stone-200" />
            <div className="h-3 w-2/3 rounded-sm bg-stone-100" />
            <div className="h-3 w-1/2 rounded-sm bg-stone-100" />
          </div>
        ))}
        <div className="min-h-24 rounded-md border border-stone-200 bg-white p-5 lg:col-span-3">
          <div className="h-2 w-28 rounded-sm bg-stone-200" />
          <div className="mt-5 h-10 border-y border-stone-100" />
        </div>
      </div>
    </div>
  );
}

export default function Home() {
  const { locale, t } = useI18n();
  const [chosenCase, setCaseData] = useState<PatientCase | null>(null);
  const [queueRevision, bumpQueue] = useState(0);
  const refreshQueue = useCallback(() => bumpQueue((value) => value + 1), []);

  useEffect(() => {
    try { window.localStorage.removeItem("patient-case-v1"); } catch { /* Browser storage is optional. */ }
  }, []);
  // The shared simulation clock: one cohort-wide moment for the sidebar list,
  // the slider and the open patient's panels. `asOf` is null until the cohort's
  // bounds load (and stays null when the backend is unreachable), which means
  // "no clock" — the list and the profile then behave time-agnostically.
  const clock = useSimulationClock();
  // The cohort clock is a demo tool, not day-to-day chrome: it lives in a debug
  // panel instead of the sidebar. Ctrl/Cmd + [ toggles it, Escape closes it.
  const [debugClock, setDebugClock] = useState(false);
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key === "[") {
        event.preventDefault();
        setDebugClock((open) => !open);
      } else if (event.key === "Escape") {
        setDebugClock(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
  const [showIntake, setShowIntake] = useState(false);
  const [automaticCase, setAutomaticCase] = useState<PatientCase | null>(null);
  const defaultId = !showIntake && !chosenCase ? latestAdmitted(clock.admissions, clock.asOf) : null;
  const caseData = chosenCase ?? (automaticCase?.case_id === defaultId ? automaticCase : null);
  const scoreStatus = useScoreStatus(caseData?.case_id ?? null, queueRevision);

  useEffect(() => {
    if (!defaultId || automaticCase?.case_id === defaultId) return;
    let stale = false;
    getCase(defaultId).then((result) => {
      if (!stale) setAutomaticCase(result);
    }).catch(() => {});
    return () => { stale = true; };
  }, [automaticCase?.case_id, defaultId]);
  // Stable (useCallback inside the hook), so the handlers below can depend on it alone.
  const refreshClock = clock.refresh;
  const asOfIso = clock.asOf === null ? null : new Date(clock.asOf).toISOString();
  // Scrubbing through the first hours after presentation, for patients that have a time-resolved record. Away from
  // the latest moment the risk panels show each model's prediction at the clock's (snapped-down) hour instead of the
  // full-window one.
  const scrub = useTimeScrub(caseData?.case_id ?? null,
    JSON.stringify([caseData?.entries.at(-1)?.entry_id, scoreStatus?.revision, scoreStatus?.status]),
    clock.asOf);
  const snapshot = scrub.snapshot;
  const latest = scrub.latest;
  const span = useMemo(() => recordSpan(latest), [latest]);
  const patientStart = clock.admissions.find(({ caseId }) => caseId === caseData?.case_id)?.start
    ?? (latest ? Date.parse(latest.presentation_time) : null);
  // While the clock is earlier than the patient's first scored moment they have
  // not been triaged yet: no score, no snapshot — a note instead, never the
  // full-window scores, which would speak for a moment that has not happened.
  const beforeTriage = scrub.beforeTriage;
  const shownRisks = beforeTriage
    ? []
    : snapshot?.predictions.length
      ? risksAt(snapshot)
      : clock.asOf === null ? (caseData?.model_risks ?? []) : [];
  const primaryRisk = shownRisks.find((r) => r.model === "embedding") ?? null;
  const narrowRisk = shownRisks.find((r) => r.model === "embedding-narrow");
  const displayRisk = primaryRisk ?? narrowRisk;
  const scoreNote = scoreStatus?.status === "pending" ? t("scorePending")
    : scoreStatus?.status === "failed" ? t("scoreFailed")
    : !displayRisk ? t("scoreUnavailable") : null;
  const decision = snapshot ? snapshot.decision : caseData?.decision;
  const narrowDecision = snapshot ? snapshot.narrow_decision : caseData?.narrow_decision;
  const disagreement = snapshot ? snapshot.disagreement : caseData?.disagreement;
  const hasTrend = latest !== null && scrub.trajectory.some(({ model }) => model === "embedding");
  const otherNotes = hasTrend && latest
    ? caseData?.entries.filter((note) => {
        const hour = noteHour(note, latest);
        const recorded = clock.asOf === null || Date.parse(note.recorded_at ?? note.created_at) <= clock.asOf;
        return recorded && (!Number.isFinite(hour) || hour < 0 || hour > (latest.cutoffs.at(-1) ?? latest.hours));
      }) ?? []
    : [];
  const timelineNotes = !hasTrend ? caseData?.entries.filter((entry) => clock.asOf === null ||
    Date.parse(entry.recorded_at ?? entry.created_at) <= clock.asOf) ?? [] : [];
  const showNotesColumn = timelineNotes.length > 0 || otherNotes.length > 0;
  const [intakeBusy, setIntakeBusy] = useState(false);
  const [addBusy, setAddBusy] = useState(false);
  const [selectBusy, setSelectBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mockMode, setMockMode] = useState(false);
  const [exportGuidance, setExportGuidance] = useState<{ key: string; value: Guidance } | null>(null);
  const guidanceVersion = `${caseData?.case_id}:${caseData?.entries.length}:${caseData?.risk?.assessed_at ?? ""}`;
  const visibleFactors = caseData?.risk_factors.filter(({ updated_at }) => clock.asOf === null ||
    Date.parse(updated_at) <= clock.asOf) ?? [];
  const brief = usePatientBrief(caseData?.case_id ?? null, caseData?.profile ?? null, visibleFactors ?? [], clock.asOf !== null);

  /** Source-text → translated-text for clinical content in the active locale. */
  const translations = useTranslations(caseData, locale);

  const handleCreate = useCallback(
    async (request: CreateCaseRequest): Promise<boolean> => {
      setIntakeBusy(true);
      setError(null);
      try {
        const result = await createCase(request);
        setCaseData(result);
        setShowIntake(false);
        setMockMode(isMockAdapter());
        refreshClock();
        refreshQueue();
        return true;
      } catch (err) {
        setError(messageFrom(err, t));
        return false;
      } finally {
        setIntakeBusy(false);
      }
    },
    [t, refreshClock, refreshQueue],
  );

  async function handleAttachTriage(caseId: string, note: string, triage: TriageAssessmentInput) {
    setIntakeBusy(true);
    setError(null);
    try {
      const result = await addEntry(caseId, { type: "visit", title: "Triage assessment", content: note, triage });
      setCaseData(result);
      setShowIntake(false);
      setMockMode(isMockAdapter());
      refreshClock();
      refreshQueue();
    } catch (err) {
      setError(messageFrom(err, t));
    } finally {
      setIntakeBusy(false);
    }
  }

  const handleAdd = useCallback(
    async (request: AddEntryRequest): Promise<boolean> => {
      if (!caseData) return false;
      setAddBusy(true);
      setError(null);
      try {
        const result = await addEntry(caseData.case_id, request);
        setCaseData(result);
        setMockMode(isMockAdapter());
        refreshClock();
        refreshQueue();
        // Jump the shared clock to the new information's own clinical time, so the chart shows the moment it arrived.
        const known = new Set(caseData.entries.map((entry) => entry.entry_id));
        const added = result.entries
          .filter((entry) => !known.has(entry.entry_id))
          .map((entry) => Date.parse(entry.created_at))
          .filter((time) => !Number.isNaN(time));
        if (added.length > 0) clock.seek(Math.max(...added));
        return true;
      } catch (err) {
        setError(messageFrom(err, t));
        return false;
      } finally {
        setAddBusy(false);
      }
    },
    [caseData, t, refreshClock, refreshQueue, clock],
  );

  // The right-click menu changed a chart: drop it if deleted, otherwise reload it if it is the open one.
  const handlePatientChanged = useCallback((caseId: string, change: "edited" | "flagged" | "deleted") => {
    if (change === "deleted") {
      setCaseData((current) => (current?.case_id === caseId ? null : current));
      setAutomaticCase((current) => (current?.case_id === caseId ? null : current));
      setMockMode(isMockAdapter());
      refreshClock();
    } else if (caseData?.case_id === caseId) {
      getCase(caseId).then(setCaseData).catch(() => {});
    }
    refreshQueue();
  }, [caseData?.case_id, refreshQueue, refreshClock]);

  // New information is scored in the background. When that finishes, reload the chart so the risk, guidance, next steps and
  // the trend all reflect the new evidence without the user doing anything.
  const lastScore = useRef<{ caseId: string | null; status: string | null | undefined; revision: number | null | undefined }>(
    { caseId: null, status: undefined, revision: undefined });
  useEffect(() => {
    const id = caseData?.case_id ?? null;
    const previous = lastScore.current;
    lastScore.current = { caseId: id, status: scoreStatus?.status, revision: scoreStatus?.revision };
    if (!id || mockMode || previous.caseId !== id || scoreStatus?.status !== "ready") return;
    const finished = previous.status === "pending"
      || (previous.revision != null && scoreStatus.revision != null && scoreStatus.revision !== previous.revision);
    if (!finished) return;
    getCase(id).then((fresh) => setCaseData((current) => (current?.case_id === id ? fresh : current))).catch(() => {});
    refreshQueue();
    refreshClock();
  }, [caseData?.case_id, scoreStatus?.status, scoreStatus?.revision, mockMode, refreshQueue, refreshClock]);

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
        setCaseData(result);
        setShowIntake(false);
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
    setCaseData(null);
    setShowIntake(true);
    setError(null);
    setMockMode(false);
  }, [mockMode, caseData, t]);

  const sidebar = useCallback(
    (close: () => void) => (
      <PatientSidebar
        activeCaseId={caseData?.case_id ?? null}
        onSelect={handleSelect}
        selectBusy={selectBusy}
        asOf={asOfIso}
        revision={queueRevision + (scoreStatus?.status === "ready" ? scoreStatus.revision ?? 0 : 0)}
        onNewPatient={handleNewPatient}
        onListed={handleListed}
        onNavigated={close}
        onPatientChanged={handlePatientChanged}
        mockMode={mockMode}
      />
    ),
    [caseData, handleSelect, selectBusy, asOfIso, queueRevision, scoreStatus, handleNewPatient, handleListed, handlePatientChanged, mockMode],
  );

  // When more information extends the patient's record, a slider parked at the old end moves on to the new end.
  const lastSpan = useRef<{ caseId: string | null; end: number }>({ caseId: null, end: 0 });
  useEffect(() => {
    const id = caseData?.case_id ?? null;
    const previous = lastSpan.current;
    lastSpan.current = { caseId: id, end: span.end };
    if (!id || previous.caseId !== id || patientStart === null || clock.asOf === null) return;
    if (span.end <= previous.end + 1e-9) return;
    const wasAtEnd = clock.asOf >= patientStart + previous.end * 3_600_000 - 60_000;
    if (wasAtEnd) clock.seek(patientStart + span.end * 3_600_000);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [span.end, caseData?.case_id]);

  const renderPatientScrubber = () => !showIntake && caseData && patientStart !== null &&
    Number.isFinite(patientStart) && clock.asOf !== null ? (
      <PatientTimeSlider
        startsAt={patientStart}
        asOf={clock.asOf}
        startHours={span.start}
        endHours={span.end}
        onSeek={(timestamp) => {
          if (!chosenCase) setCaseData(caseData);
          clock.seek(timestamp);
        }}
      />
    ) : null;

  return (
    <AppShell sidebar={sidebar}>
      {/* The debug menu: the cohort clock, summoned with Ctrl/Cmd + [ — a
          demo tool, not day-to-day chrome. A floating document over the
          sidebar's corner; the same shortcut, Escape, or the button closes. */}
      {debugClock && clock.asOf !== null && (
        <div className="fixed left-4 top-4 z-50 w-72 rounded-md border border-stone-200 bg-white p-4">
          <div className="flex items-center justify-between gap-2">
            <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">
              {t("debugTitle")}
            </p>
            <button
              type="button"
              onClick={() => setDebugClock(false)}
              aria-label={t("debugClose")}
              className="-mr-1 -mt-1 flex h-6 w-6 items-center justify-center rounded-[4px] text-xs text-stone-400 transition hover:bg-stone-100 hover:text-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
            >
              ✕
            </button>
          </div>
          <div className="mt-2">
            <TimeSlider clock={clock} />
          </div>
        </div>
      )}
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

      {showIntake ? (
        // The shell locks to one screen at lg (main is overflow-hidden), so the
        // tall intake form scrolls in its own column, like the profile columns.
        <div className="w-full lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pr-1">
          <IntakeForm onSubmit={handleCreate} onAttach={handleAttachTriage} busy={intakeBusy} />
        </div>
      ) : !caseData || beforeTriage ? (
        <BlankPatientBoard status={
          (!caseData && selectBusy) ? t("loadingProfile")
            : beforeTriage ? t("scrubBeforeTriage") : t("selectPatient")
        } />
      ) : (
        <div className="flex flex-col gap-4 lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:pr-1">
          <PatientSummaryBar
            profile={caseData.profile}
            factors={visibleFactors}
            risk={primaryRisk}
            decision={decision}
            snapshot={snapshot}
            action={
              <div className="flex flex-wrap items-center gap-2">
                <PatientExport
                  key={`export:${caseData.case_id}`}
                  patient={{ ...caseData, risk_factors: visibleFactors }}
                  brief={brief}
                  asOf={asOfIso}
                  snapshot={snapshot}
                  risks={shownRisks}
                  disagreement={disagreement}
                  trajectory={scrub.trajectory}
                  guidance={exportGuidance?.key === guidanceVersion &&
                    visibleFactors.length === caseData.risk_factors.length ? exportGuidance.value : null}
                  busy={scrub.loading}
                />
                <AddEntrySection
                  key={`add-entry:${caseData.case_id}`}
                  caseId={caseData.case_id}
                  slim
                  onEvidenceSaved={() => { refreshQueue(); refreshClock(); getCase(caseData.case_id).then(setCaseData).catch(() => {}); }}
                  onAdd={handleAdd}
                  busy={addBusy}
                  intakeContent={caseData.entries.find((entry) => entry.type === "intake")?.content ?? ""}
                  review={mockMode ? undefined : (
                    <>
                      <p className="mb-2 text-xs leading-relaxed text-stone-700">{t("reviewClinicalNotice")}</p>
                      <ReviewControls key={`review:${caseData.case_id}`} caseId={caseData.case_id} asOf={asOfIso} onSaved={refreshQueue} />
                      <ReviewedEvidence key={`evidence:${caseData.case_id}`} caseId={caseData.case_id}
                        onSaved={() => { refreshQueue(); refreshClock(); }} />
                    </>
                  )}
                />
              </div>
            }
          />

          {/* One scroll for the whole page: the columns render at their natural
              height and this container scrolls, like the mobile layout always
              has. The narrow model's comparison stays folded into the call
              behind its toggle — no separate popup when the models'
              relationship changes while scrubbing. */}
          {scoreNote && (
            <div className="rounded-md border border-stone-200 bg-white px-4 py-2 text-xs text-stone-700">
              <p role="status">{scoreNote}</p>
              {scoreStatus?.status === "failed" && (
                <button type="button" className="mt-1 underline"
                  onClick={() => void retryScore(caseData.case_id).then(refreshQueue).catch((err) => setError(messageFrom(err, t)))}>
                  {t("scoreRetry")}
                </button>
              )}
            </div>
          )}
          {displayRisk ? (
            <RiskPanel
              key={`risk:${caseData.case_id}`}
              risk={displayRisk}
              decision={primaryRisk ? decision : narrowDecision}
              narrowRisk={primaryRisk ? narrowRisk : undefined}
              narrowDisagreement={disagreement}
              profile={caseData.profile}
              recordedValues={snapshot?.driver_values}
              recordedSources={snapshot?.driver_sources}
            />
          ) : null}

          <div className={`grid gap-4 ${showNotesColumn
            ? "lg:grid-cols-3" : "lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]"}`}>
            {/* Each column is capped near the viewport height and the grid
                stretches them equal so the columns' cards align along the
                bottom. Every card is bounded by its column and scrolls
                INTERNALLY - no column scrolls its cards as a group (the
                column overflow is only an edge-case safety). The page scroll
                carries the risk document above and the trend below. */}
            {/* Column A: the guideline context, with the guideline-based
                next-steps checklist beneath it: score → guideline
                context → what to do next. The loaded guidance also feeds
                the clinical handoff export. */}
            <div className="flex min-w-0 flex-col gap-4 lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto lg:pr-1">
              <GuidancePanel
                key={guidanceVersion}
                caseId={caseData.case_id}
                refreshToken={`${caseData.entries.length}:${caseData.risk?.assessed_at ?? ""}`}
                onLoaded={(value) => setExportGuidance({ key: guidanceVersion, value })}
              />
              <NextStepsPanel
                key={`steps:${caseData.case_id}:${caseData.entries.length}:${caseData.risk?.assessed_at ?? ""}`}
                caseId={caseData.case_id}
                refreshToken={`${caseData.entries.length}:${caseData.risk?.assessed_at ?? ""}`}
              />
            </div>

            {/* Column B: everything known at the slider's moment. */}
            <div className="flex min-w-0 flex-col lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto lg:pr-1">
              <div className="mb-2 flex justify-end">
                <OutcomeReveal key={`outcome:${caseData.case_id}`} caseId={caseData.case_id} />
              </div>
              <SnapshotData scrub={scrub} />
            </div>

            {showNotesColumn && (
              <div className="flex min-w-0 flex-col lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto lg:pr-1">
                {timelineNotes.length > 0 && <Timeline entries={timelineNotes} translations={translations} />}
                {otherNotes.length > 0 && (
                  <Disclosure summary={t("scrubOtherNotes")}>
                    <Timeline entries={otherNotes} translations={translations} />
                  </Disclosure>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-col gap-2">
            {scrub.failed && <p role="status" className="text-sm text-red-700">{t("scrubError")}</p>}
            <RiskTrend
              key={`trend:${caseData.case_id}`}
              asOf={clock.asOf}
              scrub={scrub}
              entries={caseData.entries}
              translations={translations}
              scrubber={renderPatientScrubber()}
            />
          </div>
        </div>
      )}
      {beforeTriage && renderPatientScrubber()}
    </AppShell>
  );
}
