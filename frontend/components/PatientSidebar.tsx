"use client";

/**
 * Patient sidebar: the site's navigation. Brand, "New patient" action, a
 * debounced search over GET /patients, and a compact paged list of saved
 * patients — the open patient is highlighted, every other patient is one
 * click away. The list is fetched in an effect and stored together with
 * the query it answers, so "loading" is derived and the previous page
 * stays visible, dimmed, while the next one loads.
 *
 * Printed-chart system (components/chart.tsx): ink chrome, stone
 * neutrals, squared corners, stamps for badges — chrome stays ink; blue
 * appears only as a risk mark on data (the high-score triage tint and
 * the SMS alert bell); red only for the failure note's error styling.
 */

import { useEffect, useState } from "react";
import { listPatients } from "@/lib/api";
import type { PatientList, PatientSort, PatientSummary } from "@/lib/types";
import { LOCALES, languageNames, useI18n } from "@/lib/i18n";
import { Stamp } from "./chart";
import { formatPercent, formatRelativeTime } from "./ui";

const PAGE_SIZE = 20;
const SEARCH_DELAY_MS = 300;
/** Display-only triage tint: a score at/above this renders in ECG blue — a
 * scanning aid for the list, not a clinical cutoff (the number is unchanged). */
const HIGH_RISK_THRESHOLD = 0.5;
/** The picker's sort orders, in display order (contract: GET /patients?sort=). */
const SORTS: { value: PatientSort; key: "sortRecent" | "sortRisk" | "sortName" }[] = [
  { value: "recent", key: "sortRecent" },
  { value: "risk", key: "sortRisk" },
  { value: "name", key: "sortName" },
];

type Loaded = { key: string; data: PatientList } | { key: string; error: true };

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

  const key = `${query}|${offset}|${sort}`;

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
    let cancelled = false;
    listPatients({ q: query, limit: PAGE_SIZE, offset, sort })
      .then((data) => {
        if (cancelled) return;
        setLoaded({ key, data });
        onListed?.();
      })
      .catch(() => {
        if (!cancelled) setLoaded({ key, error: true });
      });
    return () => {
      cancelled = true;
    };
  }, [key, query, offset, sort, onListed]);

  const current = loaded && loaded.key === key ? loaded : null;
  const loading = current === null;
  const data = loaded && "data" in loaded ? loaded.data : null;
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

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Brand */}
      <div className="px-5 pt-5 pb-4">
        <h1 className="text-lg font-bold leading-tight tracking-tight text-stone-900">
          {t("appTitle")}
        </h1>
      </div>

      {/* New patient */}
      <div className="px-4 pb-4">
        <button
          type="button"
          onClick={startNew}
          className="w-full rounded-[4px] bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-700 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
        >
          {t("newPatient")}
        </button>
      </div>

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

      {/* Sort order (server-side; the dropdown names the order it applies). */}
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

      {/* List */}
      <nav
        aria-label={t("patientsTitle")}
        aria-busy={loading}
        className={`mt-2 flex min-h-0 flex-1 flex-col transition-opacity ${loading ? "opacity-60" : ""}`}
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
          <ul className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
            {(data?.items ?? []).map((patient) => {
              const active = patient.case_id === activeCaseId;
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
                            {displayName(patient)}
                          </span>
                          {patient.source !== "app" && (
                            <span title={patient.source}>
                              <Stamp tone="ink">{t("syntheticBadge")}</Stamp>
                            </span>
                          )}
                        </span>
                      </span>
                      <span className="shrink-0 text-right text-xs">
                        {chosen === patient.case_id && selectBusy ? (
                          <span className="font-medium text-stone-700">{t("openingPatient")}</span>
                        ) : (
                          <>
                            {patient.hospital_num !== null && (
                              <span className="block text-stone-500">
                                {t("hospitalLabel")(patient.hospital_num)}
                              </span>
                            )}
                            {/* The primary model's score, alone — the model
                                names and the second model live on the profile. */}
                            {patient.risks.length > 0 && (
                              <span
                                className={`block font-mono text-sm font-medium ${
                                  patient.risks[0].score >= HIGH_RISK_THRESHOLD
                                    ? "text-blue-700"
                                    : "text-stone-900"
                                }`}
                              >
                                {formatPercent(patient.risks[0].score)}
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
            })}
          </ul>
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

      {/* Footer: status + language */}
      <div className="space-y-2 px-4 py-3">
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
