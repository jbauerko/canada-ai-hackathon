"use client";

/**
 * Patient sidebar: the site's navigation. Brand, "New patient" action, a
 * debounced search over GET /patients, and a compact paged list of saved
 * patients — the open patient is highlighted, every other patient is one
 * click away. The list is fetched in an effect and stored together with
 * the query it answers, so "loading" is derived and the previous page
 * stays visible, dimmed, while the next one loads.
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

import { useEffect, useState, type ReactNode } from "react";
import { getReviewQueue, listPatients } from "@/lib/api";
import { HIGH_RISK_DISPLAY } from "@/lib/flags";
import type { PatientList, PatientSort, PatientSummary, ReviewPage, ReviewRow } from "@/lib/types";
import { LOCALES, languageNames, useI18n } from "@/lib/i18n";
import { formatPercent, formatTimestamp, formatRelativeTime } from "./ui";
import { Stamp } from "./chart";

const PAGE_SIZE = 20;
const SEARCH_DELAY_MS = 300;
/** The picker's sort orders, in display order (contract: GET /patients?sort=). */
const SORTS: { value: PatientSort; key: "sortRecent" | "sortRisk" | "sortName" }[] = [
  { value: "recent", key: "sortRecent" },
  { value: "risk", key: "sortRisk" },
  { value: "name", key: "sortName" },
];

type Loaded = { key: string; asOf: string | null; data: PatientList | ReviewPage } | { key: string; error: true };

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
  /** Shows the mock-data stamp in the footer when the backend is unreachable. */
  mockMode: boolean;
}) {
  const { locale, setLocale, t } = useI18n();
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [sort, setSort] = useState<PatientSort>("recent");
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);

  const key = `${query}|${offset}|${sort}|${asOf ?? ""}|${revision}`;

  // Debounce the search box into the applied query.
  useEffect(() => {
    if (input === query) return;
    const timer = setTimeout(() => {
      setQuery(input);
      setOffset(0);
    }, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [input, query]);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const params = { q: query, limit: PAGE_SIZE, offset, asOf };
    const request = getReviewQueue({ ...params, rerank: false }, controller.signal).catch((error) => {
      if (asOf || controller.signal.aborted) throw error;
      return listPatients({ q: query, limit: PAGE_SIZE, offset, sort }, controller.signal);
    });
    request.then((data) => {
      if (controller.signal.aborted) return;
      if (data.offset !== offset && "ranking" in data) setOffset(data.offset);
      setLoaded({ key, asOf: asOf ?? null, data });
      onListed?.();
      if ("ranking" in data) {
        timer = setTimeout(() => {
          void getReviewQueue({ ...params, rerank: true }, controller.signal)
            .then((ranked) => {
              if (!controller.signal.aborted && ranked.ranking === "cohere") {
                setLoaded({ key, asOf: asOf ?? null, data: ranked });
              }
            })
            .catch(() => {});
        }, 800);
      }
    }).catch(() => {
      if (!controller.signal.aborted) setLoaded({ key, error: true });
    });

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [key, query, offset, sort, asOf, onListed]);

  const current = loaded && loaded.key === key ? loaded : null;
  const loading = current === null;
  const data = loaded && "data" in loaded && (!asOf || (loaded.asOf && loaded.asOf <= asOf)) ? loaded.data : null;
  const failed = current !== null && "error" in current;
  const total = data?.total ?? 0;

  const pick = (caseId: string) => {
    setChosen(caseId);
    onSelect(caseId);
    onNavigated();
  };

  const startNew = () => {
    onNewPatient();
    onNavigated();
  };

  /** Sorting is the server's job; switching it refetches from the first page. */
  const changeSort = (next: PatientSort) => {
    if (next === sort) return;
    setSort(next);
    setOffset(0);
  };

  const displayName = (patient: PatientSummary): string =>
    patient.name ?? t("unnamedPatient");

  /** The queue row's reason: why this patient ranks where they do (the backend's
   * priority band). Scored patients show their number instead — no chip. */
  const priorityLabel = (reason: ReviewRow["priority_reason"]): string | null => {
    switch (reason) {
      case "escalated":
        return t("queuePriorityEscalated");
      case "ctas_immediate":
        return t("queuePriorityCtas");
      case "flagged":
        return t("queuePriorityFlagged");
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

  /** One patient row, shared by every section of the list. */
  const renderItem = (patient: PatientSummary) => {
    const active = patient.case_id === activeCaseId;
    const review = "review_state" in patient ? patient as ReviewRow : null;
    const score = patient.risks.find(({ model }) => model === "embedding");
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
      <li key={patient.case_id}>
        <button
          type="button"
          disabled={selectBusy}
          onClick={() => pick(patient.case_id)}
          aria-current={active ? "true" : undefined}
          title={demographics || undefined}
          className={`flex w-full items-center gap-3 rounded-[4px] border px-3 py-2.5 text-left transition focus:outline-none focus:ring-2 focus:ring-stone-900/20 disabled:cursor-wait ${
            active
              ? "border-stone-300 bg-stone-100"
              : "border-transparent hover:bg-stone-50"
          }`}
        >
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[3px] bg-stone-100 font-mono text-sm font-semibold text-stone-600">
            {displayName(patient).charAt(0).toUpperCase()}
          </span>
          <span className="min-w-0 flex-1">
            <span className="flex items-center gap-1.5">
              <span className="truncate text-sm font-medium text-stone-900">
                {review?.queue_rank ? `#${review.queue_rank} · ` : ""}{displayName(patient)}
              </span>
              {review && priorityLabel(review.priority_reason) && (
                <Stamp tone={review.priority_reason === "estimate_pending" ? "amber" : "blue"}>
                  {priorityLabel(review.priority_reason)}
                </Stamp>
              )}
            </span>
            {review && !review.waiting && (
              <span className="mt-1 block space-y-0.5 text-xs text-stone-600">
                <span className="block font-medium">{t("reviewProcessed")}</span>
                <span className="block">{t("reviewMiOutcome")} · {review.had_mi == null
                  ? t("reviewUndocumented") : review.had_mi ? t("reviewYes") : t("reviewNo")}</span>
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
          {data.ranking === "cohere" ? t("queueCohere")((data as ReviewPage).reranked_count) : t("queueLocal")}
        </p>
      )}
      {/* List */}
      <nav
        aria-label={t("patientsTitle")}
        aria-busy={loading}
        className="mt-2 flex min-h-0 flex-1 flex-col"
      >
        {failed ? (
          <p className="mx-4 mt-2 rounded-[4px] bg-red-50 px-3 py-2 text-xs text-red-700">
            {t("patientListError")}
          </p>
        ) : data && data.items.length === 0 && !loading ? (
          <p className="px-5 py-8 text-center text-xs text-stone-400">
            {query ? t("noPatientsFound") : t("noPatientsYet")}
          </p>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
            {split ? (
              <>
                {/* The waiting queue: still inside their 6-hour scored window
                    at the clock's moment. */}
                <section aria-label={t("waitingTitle")(waitingItems.length)}>
                  <h2 className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">
                    {t("waitingTitle")(waitingItems.length)}
                  </h2>
                  {waitingItems.length === 0 ? (
                    <p className="px-3 pb-1 text-xs text-stone-400">{t("waitingEmpty")}</p>
                  ) : (
                    <ul className="space-y-0.5">{waitingItems.map(renderItem)}</ul>
                  )}
                </section>
                {/* Processed cases include completed reviews and expired queue entries. */}
                <section
                  aria-label={t("recordedTitle")(recordedItems.length)}
                  className="mt-2 border-t border-stone-200 pt-1"
                >
                  <h2 className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">
                    {t("recordedTitle")(recordedItems.length)}
                  </h2>
                  {recordedItems.length === 0 ? (
                    <p className="px-3 pb-1 text-xs text-stone-400">{t("recordedEmpty")}</p>
                  ) : (
                    <ul className="space-y-0.5">{recordedItems.map(renderItem)}</ul>
                  )}
                </section>
              </>
            ) : (
              <ul className="space-y-0.5">{all.map(renderItem)}</ul>
            )}
          </div>
        )}

        {data && total > PAGE_SIZE && (
          <div className="flex items-center justify-between px-4 pt-1 pb-2">
            <button
              type="button"
              onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
              disabled={offset === 0 || loading}
              className="rounded-[4px] border border-stone-300 px-2.5 py-1 text-xs font-medium text-stone-700 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {t("previousPage")}
            </button>
            <button
              type="button"
              onClick={() => setOffset(offset + PAGE_SIZE)}
              disabled={offset + PAGE_SIZE >= total || loading}
              className="rounded-[4px] border border-stone-300 px-2.5 py-1 text-xs font-medium text-stone-700 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {t("nextPage")}
            </button>
          </div>
        )}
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
    </div>
  );
}
