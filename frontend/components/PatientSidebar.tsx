"use client";

/**
 * Patient sidebar: the site's navigation. Brand, "New patient" action, a
 * debounced search, and a continuously scrolling list of patient charts.
 *
 * The review queue uses the simulation clock when present and the server's
 * current time otherwise. Clinician review state controls the waiting and
 * recorded sections. The mock adapter offers a flat patient list.
 *
 * Printed-chart system (components/chart.tsx): ink chrome, stone
 * neutrals, squared corners, stamps for badges — the sidebar is chrome;
 * blue appears only as risk marks on data (priority stamps, escalated
 * reviews, flagged scores, the SMS alert bell), the failure note keeps
 * the app-wide error red.
 */

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { deletePatient, getReviewQueue, listPatients } from "@/lib/api";
import { PatientContextMenu, type PatientChange, type PatientMenuTarget } from "./PatientContextMenu";
import { HIGH_RISK_DISPLAY } from "@/lib/flags";
import type { PatientList, PatientSort, PatientSummary, ReviewPage, ReviewRow } from "@/lib/types";
import { LOCALES, languageNames, useI18n } from "@/lib/i18n";
import { formatPercent, formatTimestamp, formatRelativeTime } from "./ui";
import { Stamp } from "./chart";

const PAGE_SIZE = 20;
const MAX_REQUEST_SIZE = 100;
const SEARCH_DELAY_MS = 300;
/** The picker's sort orders, in display order (contract: GET /patients?sort=). */
const SORTS: { value: PatientSort; key: "sortRecent" | "sortRisk" | "sortName" }[] = [
  { value: "recent", key: "sortRecent" },
  { value: "risk", key: "sortRisk" },
  { value: "name", key: "sortName" },
];

type QueueList = PatientList & Partial<Pick<ReviewPage, "ranking" | "reranked_count" | "waiting_total">>;
type Loaded = { key: string; viewKey: string; asOf: string | null; data: QueueList };

/** The SMS-alert bell glyph: a small outline bell in ECG blue (DESIGN.md:
 *  blue flags risk), drawn inline — text glyphs stay for chrome marks. */
function AlertBell() {
  return (
    <svg
      viewBox="0 0 24 24"
      aria-hidden="true"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className="h-3.5 w-3.5"
    >
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
      <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
    </svg>
  );
}

export function PatientSidebar({
  activeCaseId,
  onSelect,
  selectBusy,
  asOf,
  revision,
  clock,
  onNewPatient,
  onListed,
  onNavigated,
  onPatientChanged,
  onDeleted,
  mockMode,
}: {
  /** Case id of the open patient, highlighted in the list. */
  activeCaseId: string | null;
  /** Called with the case id of the chosen patient. */
  onSelect: (caseId: string) => void;
  /** True while the parent is loading the chosen patient; disables the list. */
  selectBusy: boolean;
  /** The shared simulation clock's moment (ISO string): the list shows the patients that had entered by then,
   *  each at their own recorded triage time. Null when there is no clock (mock mode) — a time-agnostic list. */
  asOf?: string | null;
  revision: number;
  /** The shared cohort clock's control block, riding at the top of the sidebar. */
  clock?: ReactNode;
  /** Back to the intake form (mock-profile confirm handled by the parent). */
  onNewPatient: () => void;
  /** Called after each list response, so the parent can reflect mock-adapter use. Must be referentially stable
   *  (useCallback): it is an effect dependency, so a new function each render would refetch in a loop. */
  onListed?: () => void;
  /** Closes the mobile drawer after a navigation. */
  onNavigated: () => void;
  /** A patient was flagged, edited or deleted from the right-click menu. */
  onPatientChanged?: (caseId: string, change: PatientChange) => void;
  /** Called after a patient was deleted here, so the parent can clear an open
   * profile and refresh its own state. */
  onDeleted?: (caseId: string) => void;
  /** Shows the mock-data stamp in the footer when the backend is unreachable. */
  mockMode: boolean;
}) {
  const { locale, setLocale, t } = useI18n();
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<PatientSort>("recent");
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [menu, setMenu] = useState<PatientMenuTarget | null>(null);
  const closeMenu = useCallback(() => setMenu(null), []);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [deleteFailed, setDeleteFailed] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const sentinel = useRef<HTMLDivElement>(null);
  const observeCommittedList = useRef<(() => void) | null>(null);
  const depth = useRef({ viewKey: "", count: PAGE_SIZE });

  const viewKey = JSON.stringify([query, sort]);
  const key = JSON.stringify([viewKey, asOf, revision, retry]);

  // Debounce the search box into the applied query.
  useEffect(() => {
    if (input === query) return;
    const timer = setTimeout(() => setQuery(input), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [input, query]);

  useEffect(() => {
    const controller = new AbortController();
    const root = scroller.current;
    const target = sentinel.current;
    if (depth.current.viewKey !== viewKey) {
      depth.current = { viewKey, count: PAGE_SIZE };
      if (root) root.scrollTop = 0;
    }
    let list: QueueList | null = null;
    let observer: IntersectionObserver | undefined;
    let rerankTimer: ReturnType<typeof setTimeout> | undefined;
    let fallback = false;
    let appending = false;
    let reranking = false;
    let appendFailed = false;
    const requestTime = asOf ?? new Date().toISOString();

    async function fetchBatch(limit: number, offset: number, rerank: boolean): Promise<QueueList> {
      const params = { q: query, limit, offset, asOf: requestTime };
      if (!fallback) {
        try {
          return await getReviewQueue({ ...params, rerank }, controller.signal);
        } catch (error) {
          if (asOf || offset || rerank || controller.signal.aborted) throw error;
          fallback = true;
        }
      }
      return listPatients({ q: query, limit, offset, sort }, controller.signal);
    }

    async function fetchPrefix(count: number, rerank: boolean): Promise<QueueList | null> {
      const first = await fetchBatch(Math.min(count, MAX_REQUEST_SIZE), 0, rerank);
      if (rerank && first.ranking !== "cohere") return null;
      const items = [...first.items];
      for (let offset = items.length; offset < Math.min(first.total, count);) {
        const batch = await fetchBatch(Math.min(count - offset, MAX_REQUEST_SIZE), offset, rerank);
        if (batch.ranking !== first.ranking || batch.offset !== offset || !batch.items.length) return null;
        items.push(...batch.items);
        offset += batch.items.length;
      }
      return { ...first, items };
    }

    function publish(data: QueueList) {
      if (controller.signal.aborted) return;
      list = data;
      setLoaded({ key, viewKey, asOf: asOf ?? null, data });
      onListed?.();
    }

    function observeMore() {
      if (!controller.signal.aborted && !appendFailed && target && list && list.items.length < list.total) observer?.observe(target);
    }

    async function append() {
      if (!list || list.items.length >= list.total) return;
      const previous = list;
      const offset = previous.items.length;
      observer?.disconnect();
      setLoadingMore(key);
      try {
        const batch = await fetchBatch(PAGE_SIZE, offset, previous.ranking === "cohere");
        const matches = batch.ranking === previous.ranking && batch.offset === offset && batch.items.length > 0;
        const known = new Set(previous.items.map(({ case_id }) => case_id));
        const combined = matches && !batch.items.some(({ case_id }) => known.has(case_id))
          ? { ...batch, items: [...previous.items, ...batch.items] }
          : await fetchPrefix(offset + PAGE_SIZE, false);
        if (!combined) throw new Error("Queue changed during load");
        if (controller.signal.aborted) return;
        depth.current.count = Math.max(depth.current.count, combined.items.length);
        publish(combined);
      } catch {
        if (!controller.signal.aborted) {
          appendFailed = true;
          setLoadError(key);
        }
      } finally {
        if (!controller.signal.aborted) setLoadingMore(null);
      }
    }

    async function rerank() {
      if (!list) return;
      if (appending) {
        rerankTimer = setTimeout(() => void rerank(), 150);
        return;
      }
      reranking = true;
      observer?.disconnect();
      let ranked: QueueList | null = null;
      try {
        ranked = await fetchPrefix(Math.max(list.items.length, PAGE_SIZE), true);
        if (ranked) publish(ranked);
      } catch {
        // Keep the existing local order when reranking is unavailable.
      } finally {
        reranking = false;
        if (!ranked) observeMore();
      }
    }

    if (root && target) {
      observer = new IntersectionObserver((entries) => {
        if (controller.signal.aborted || appending || reranking || appendFailed || !entries.some(({ isIntersecting }) => isIntersecting)) return;
        appending = true;
        void append().finally(() => { appending = false; });
      }, { root, rootMargin: "0px 0px 160px 0px" });
    }
    observeCommittedList.current = observeMore;
    void fetchPrefix(depth.current.count, false).then((data) => {
      if (!data) throw new Error("Queue changed during load");
      if (controller.signal.aborted) return;
      publish(data);
      if (data.ranking) rerankTimer = setTimeout(() => void rerank(), 800);
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(key);
    });

    return () => {
      clearTimeout(rerankTimer);
      observer?.disconnect();
      controller.abort();
      observeCommittedList.current = null;
    };
  }, [key, viewKey, query, sort, asOf, onListed]);

  useEffect(() => {
    if (loaded?.key === key) observeCommittedList.current?.();
  }, [key, loaded]);

  const failed = loadError === key;
  const loading = loaded?.key !== key && !failed;
  const data = loaded?.viewKey === viewKey && (!asOf || (loaded.asOf && loaded.asOf <= asOf)) ? loaded.data : null;

  const pick = (caseId: string) => {
    setChosen(caseId);
    onSelect(caseId);
    onNavigated();
  };

  const startNew = () => {
    onNewPatient();
    onNavigated();
  };

  /** Delete a chart after an explicit confirm (contract: DELETE /cases/{id}).
   * The parent drops an open profile for the deleted case; the list refetches. */
  const remove = async (patient: PatientSummary) => {
    if (deleting !== null) return;
    if (!window.confirm(t("deletePatientConfirm")(displayName(patient)))) return;
    setDeleting(patient.case_id);
    setDeleteFailed(false);
    try {
      await deletePatient(patient.case_id);
      if (chosen === patient.case_id) setChosen(null);
      onDeleted?.(patient.case_id);
      setRetry((value) => value + 1);
    } catch {
      setDeleteFailed(true);
    } finally {
      setDeleting(null);
    }
  };

  /** Sorting is the server's job; switching it refetches from the first page. */
  const changeSort = (next: PatientSort) => {
    if (next === sort) return;
    setSort(next);
  };

  const displayName = (patient: PatientSummary): string =>
    patient.name ?? t("unnamedPatient");

  /** The queue row's reason: why this patient ranks where they do (the backend's
   * priority band). Scored patients show their number instead — no chip: the
   * score's size and colour say who is flagged, a "Flagged" chip would only
   * repeat it. */
  const priorityLabel = (reason: ReviewRow["priority_reason"]): string | null => {
    switch (reason) {
      case "escalated":
        return t("queuePriorityEscalated");
      case "ctas_immediate":
        return t("queuePriorityCtas");
      case "estimate_pending":
        return t("queuePriorityPending");
      default:
        return null;
    }
  };

  const split = asOf != null || Boolean(data && "ranking" in data);
  const all = data?.items ?? [];
  const waitingItems = split ? all.filter((patient) => patient.waiting === true) : [];
  const recordedItems = split ? all.filter((patient) => patient.waiting !== true) : all;
  const waitingTotal = data?.waiting_total ?? waitingItems.length;
  const processedTotal = (data?.total ?? waitingTotal) - waitingTotal;

  /** One patient row, shared by every section of the list. */
  const renderItem = (patient: PatientSummary) => {
    const active = patient.case_id === activeCaseId;
    const review = "review_state" in patient ? patient as ReviewRow : null;
    // The row's flag is the flat signal the queue rows actually carry
    // (Disagreement is nested on the case, not the row): narrow-only means
    // the narrow model flags and the embedding model does not.
    const narrowOnly = patient.flag === "narrow_only";
    const score = patient.risks.find(({ model }) => model === (narrowOnly ? "embedding-narrow" : "embedding"))
      ?? patient.risks.find(({ model }) => model === "embedding-narrow");
    const priority = priorityLabel(review?.priority_reason ?? null);
    const waiting = patient.waiting === true;
    // Demographics live on the profile; the row keeps them as a hover tooltip.
    const demographics = [
      patient.age !== null ? t("ageYears")(patient.age) : null,
      patient.sex === "male"
        ? t("male")
        : patient.sex === "female"
          ? t("female")
          : null,
    ]
      .filter(Boolean)
      .join(" · ");
    // Same hover pattern as the demographics: the bell is a glyph,
    // the alert's relative time rides its tooltip.
    const alertTitle = patient.alerted_at
      ? t("smsAlertBadge")(formatRelativeTime(patient.alerted_at, locale))
      : null;
    return (
      <li key={patient.case_id} className="flex items-start gap-1" onContextMenu={(event) => {
        event.preventDefault();
        setMenu({ x: event.clientX, y: event.clientY, patient, flagged: review?.escalated === true });
      }}>
        <button
          type="button"
          disabled={selectBusy}
          onClick={() => pick(patient.case_id)}
          aria-current={active ? "true" : undefined}
          title={demographics || undefined}
          className={`flex min-w-0 flex-1 items-center gap-3 rounded-[4px] border px-3 py-2.5 text-left transition focus:outline-none focus:ring-2 focus:ring-stone-900/20 disabled:cursor-wait ${
            active ? "border-stone-400 bg-white ring-1 ring-stone-300"
              : waiting ? "border-transparent bg-white/70 hover:border-sky-200 hover:bg-white"
              : "border-transparent hover:bg-white/80"
          }`}
        >
          <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-[3px] font-mono text-sm font-semibold ${
            waiting ? "bg-sky-100 text-sky-900" : "bg-stone-200/70 text-stone-600"
          }`}>
            {displayName(patient).charAt(0).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5">
              <span className="truncate text-sm font-medium text-stone-900">
                {review?.queue_rank ? `#${review.queue_rank} · ` : ""}{displayName(patient)}
              </span>
              {priority && (
                <Stamp tone={review?.priority_reason === "estimate_pending" ? "amber" : "blue"}>
                  {priority}
                </Stamp>
              )}
            </span>
            {review && !review.waiting && (
              <span className="mt-1 block space-y-0.5 text-xs text-stone-600">
                <span className="block font-medium">{t("reviewProcessed")}</span>
                <span className="block">{review.had_mi == null
                  ? t("reviewMiUnknown") : review.had_mi ? t("reviewMiOutcome") : t("reviewNoMi")}</span>
                <span className="block">{t("reviewMiAttention")} · {review.received_mi_attention != null
                  ? review.received_mi_attention ? t("reviewYes") : t("reviewNo")
                  : review.had_mi === false ? t("reviewNotApplicable") : t("reviewUndocumented")}</span>
              </span>
            )}
          </span>
          <span className="shrink-0 text-right text-xs">
            {chosen === patient.case_id && selectBusy ? (
              <span className="font-medium text-stone-700">{t("openingPatient")}</span>
            ) : (
              <>
                {review?.triage_acuity != null && <span className="block text-stone-600">CTAS {review.triage_acuity}</span>}
                {review?.waiting && review.escalated && <span className="block font-semibold text-blue-800">{t("reviewEscalated")}</span>}
                {score && (
                  <span className={`block font-mono text-sm font-medium ${
                    score.score >= HIGH_RISK_DISPLAY ? "text-red-700" : patient.flagged ? "text-blue-700" : "text-stone-900"
                  }`}>
                    {formatPercent(score.score)}
                  </span>
                )}
                {review?.estimate_status === "pending" && <span className="block text-stone-600">{t("scorePending")}</span>}
                {review?.estimate_status === "failed" && <span className="block text-amber-800">{t("scoreFailed")}</span>}
                {!score && (!review || review.estimate_status === "unavailable") && <span className="block text-stone-600">{t("scoreUnavailable")}</span>}
                {review?.review_state === "reviewing" && <span className="block text-stone-600">{t("reviewInProgress")}</span>}
                {review?.review_state === "reviewed" && <span className="block text-stone-600">{t("reviewComplete")}</span>}
                {review?.review_state === "left" && <span className="block text-stone-600">{t("reviewLeft")}</span>}
                {review?.score_as_of && (
                  <span className="block text-stone-500" title={formatTimestamp(review.score_as_of, locale)}>
                    {new Date(review.score_as_of).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}
                  </span>
                )}
              </>
            )}
          </span>
          {/* SMS alert: a small bell at the row's trailing edge —
              the tooltip carries the alert's relative time. */}
          {alertTitle && (
            <span title={alertTitle} className="shrink-0 text-blue-700">
              <AlertBell />
              <span className="sr-only">{alertTitle}</span>
            </span>
          )}
        </button>
        {/* Delete chart: a quiet chrome mark at the row's trailing edge —
            destructive red on hover; an explicit confirm follows. */}
        <button
          type="button"
          disabled={deleting === patient.case_id}
          onClick={() => void remove(patient)}
          aria-label={t("deletePatientAria")(displayName(patient))}
          className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-[4px] text-xs text-stone-400 transition hover:bg-red-50 hover:text-red-700 focus:outline-none focus:ring-2 focus:ring-stone-900/20 disabled:cursor-wait"
        >
          ✕
        </button>
      </li>
    );
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Brand */}
      <div className="px-5 pt-5 pb-4">
        <h1 className="text-lg font-bold leading-tight tracking-tight text-stone-900">
          {t("appTitle")}
        </h1>
      </div>

      {/* The shared cohort clock rides at the top of the navigation; the new
          patient action moved to the sidebar's foot. */}
      {clock && <div className="px-4 pb-4">{clock}</div>}

      {/* Search */}
      <div className="px-4">
        <label className="block">
          <span className="sr-only">{t("searchLabel")}</span>
          <input
            type="search"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={t("searchPlaceholder")}
            maxLength={100}
            className="w-full rounded-[4px] border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
          />
        </label>
      </div>

      {/* The fallback list offers an explicit sort. The review queue has its own ordering. */}
      {!split && (
        <div className="mt-2 px-4">
          <select
            value={sort}
            onChange={(e) => changeSort(e.target.value as PatientSort)}
            aria-label={t("patientsSort")}
            className="w-full rounded-[4px] border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
          >
            {SORTS.map((option) => (
              <option key={option.value} value={option.value}>
                {t(option.key)}
              </option>
            ))}
          </select>
        </div>
      )}

      {split && data && "ranking" in data && (
        <p className="mx-4 mt-2 text-xs text-stone-600">
          {data.ranking === "cohere" ? t("queueCohere")(data.reranked_count ?? 0) : t("queueLocal")}
        </p>
      )}
      {deleteFailed && (
        <p role="alert" className="mx-4 mt-2 rounded-[4px] border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          {t("deletePatientFailed")}
        </p>
      )}
      {/* List */}
      <nav
        aria-label={t("patientsTitle")}
        aria-busy={loading || loadingMore === key}
        className="mt-2 flex min-h-0 flex-1 flex-col"
      >
        <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-3 pb-2">
          {data && all.length === 0 && !loading && !failed && (
            <p className="px-5 py-8 text-center text-xs text-stone-500">
              {query ? t("noPatientsFound") : t("noPatientsYet")}
            </p>
          )}
          {all.length > 0 && (split ? (
            <>
              <section aria-label={t("waitingTitle")(waitingTotal)} className="rounded-lg border border-sky-200 bg-sky-50">
                <h2 className="rounded-t-lg bg-sky-900 px-3 py-2 text-xs font-semibold text-white">
                  {t("waitingTitle")(waitingTotal)}
                </h2>
                {waitingItems.length === 0 ? (
                  <p className="px-3 py-2 text-xs text-sky-900">{t("waitingEmpty")}</p>
                ) : (
                  <ul className="space-y-1 p-1">{waitingItems.map(renderItem)}</ul>
                )}
              </section>
              {(recordedItems.length > 0 || waitingItems.length >= waitingTotal) && (
                <section
                  aria-label={t("recordedTitle")(processedTotal)}
                  className="mt-4 rounded-lg border border-stone-300 bg-stone-100"
                >
                  <h2 className="rounded-t-lg border-b border-stone-300 bg-stone-200 px-3 py-2 text-xs font-semibold text-stone-800">
                    {t("recordedTitle")(processedTotal)}
                  </h2>
                  {processedTotal === 0 ? (
                    <p className="px-3 py-2 text-xs text-stone-600">{t("recordedEmpty")}</p>
                  ) : (
                    <ul className="divide-y divide-stone-200 p-1">{recordedItems.map(renderItem)}</ul>
                  )}
                </section>
              )}
            </>
          ) : (
            <ul className="space-y-1">{all.map(renderItem)}</ul>
          ))}
          {failed && (
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded bg-red-50 p-2 text-xs text-red-800">
              <p role="status">{t("patientListError")}</p>
              <button type="button" onClick={() => setRetry((attempt) => attempt + 1)}
                className="rounded border border-red-300 px-2 py-1 hover:bg-white">
                {t("retryPatientList")}
              </button>
            </div>
          )}
          {((loading && !data) || loadingMore === key) && (
            <p role="status" className="px-3 py-2 text-center text-xs text-stone-600">{t("loadingProfile")}</p>
          )}
          <div ref={sentinel} className="h-px" aria-hidden="true" />
        </div>
      </nav>

      {/* Footer: new patient, status + language */}
      <div className="space-y-2 px-4 py-3">
        <button
          type="button"
          onClick={startNew}
          className="w-full rounded-[4px] bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-700 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
        >
          {t("newPatient")}
        </button>
        {mockMode && (
          <Stamp tone="amber" title={t("mockBadgeTitle")}>
            {t("mockBadge")}
          </Stamp>
        )}
        <select
          value={locale}
          onChange={(e) => setLocale(e.target.value as (typeof LOCALES)[number])}
          aria-label={t("languageLabel")}
          className="w-full rounded-[4px] border border-stone-300 bg-white px-2.5 py-1.5 text-xs font-medium text-stone-700 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
        >
          {LOCALES.map((option) => (
            <option key={option} value={option}>
              {languageNames[option]}
            </option>
          ))}
        </select>
      </div>
      <PatientContextMenu
        target={menu}
        asOf={asOf ?? null}
        onClose={closeMenu}
        onChanged={(caseId, change) => onPatientChanged?.(caseId, change)}
      />
    </div>
  );
}
