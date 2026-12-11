"use client";

/**
 * Patient sidebar: the site's navigation. Brand, "New patient" action, a
 * debounced search over GET /patients, and a compact paged list of saved
 * patients — the open patient is highlighted, every other patient is one
 * click away, and every row carries a delete action (DELETE /cases/{id}).
 * The list is fetched in an effect and stored together with the query it
 * answers, so "loading" is derived and the previous page stays visible,
 * dimmed, while the next one loads.
 *
 * Printed-chart system (components/chart.tsx): ink chrome, stone
 * neutrals, squared corners, stamps for badges — the sidebar is chrome,
 * so no red here (the destructive hover and the failure note are the
 * app-wide error red, not a risk mark).
 */

import { useEffect, useState } from "react";
import { deletePatient, listPatients } from "@/lib/api";
import type { PatientList, PatientSummary } from "@/lib/types";
import { LOCALES, languageNames, useI18n } from "@/lib/i18n";
import { modelTerms } from "@/lib/i18n/terms";
import { Stamp } from "./chart";
import { formatPercent } from "./ui";

const PAGE_SIZE = 20;
const SEARCH_DELAY_MS = 300;

type Loaded = { key: string; data: PatientList } | { key: string; error: true };

export function PatientSidebar({
  activeCaseId,
  onSelect,
  selectBusy,
  onNewPatient,
  onListed,
  onDeleted,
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
  /** Called with the case id of a deleted patient, so the parent can clear an open profile. */
  onDeleted?: (caseId: string) => void;
  /** Closes the mobile drawer after a navigation. */
  onNavigated: () => void;
  /** Shows the mock-data stamp in the footer when the backend is unreachable. */
  mockMode: boolean;
}) {
  const { locale, setLocale, t } = useI18n();
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [deleteBusyId, setDeleteBusyId] = useState<string | null>(null);
  const [deleteFailed, setDeleteFailed] = useState(false);
  /** Bumped after a delete so the list refetches without leaving the page. */
  const [tick, setTick] = useState(0);

  const key = `${query}|${offset}|${tick}`;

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
    listPatients({ q: query, limit: PAGE_SIZE, offset })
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
  }, [key, query, offset, onListed]);

  const current = loaded && loaded.key === key ? loaded : null;
  const loading = current === null;
  const data = loaded && "data" in loaded ? loaded.data : null;
  const failed = current !== null && "error" in current;
  const total = data?.total ?? 0;
  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(offset + PAGE_SIZE, total);

  const pick = (caseId: string) => {
    setChosen(caseId);
    onSelect(caseId);
    onNavigated();
  };

  const startNew = () => {
    onNewPatient();
    onNavigated();
  };

  const confirmDelete = (patient: PatientSummary) => {
    if (!window.confirm(t("deletePatientConfirm")(displayName(patient)))) return;
    setDeleteBusyId(patient.case_id);
    setDeleteFailed(false);
    deletePatient(patient.case_id)
      .then(() => {
        setTick((value) => value + 1); // refetch the list
        if (patient.case_id === activeCaseId) {
          onDeleted?.(patient.case_id);
          onNavigated(); // close the mobile drawer over the now-empty profile
        }
      })
      .catch(() => setDeleteFailed(true))
      .finally(() => setDeleteBusyId(null));
  };

  const displayName = (patient: PatientSummary): string =>
    patient.name ?? t("unnamedPatient");

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Brand */}
      <div className="px-5 pt-5 pb-4">
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-stone-500">
          {t("eyebrow")}
        </p>
        <h1 className="mt-0.5 text-lg font-bold tracking-tight text-stone-900">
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

      {/* List */}
      <nav
        aria-label={t("patientsTitle")}
        aria-busy={loading}
        className={`mt-2 flex min-h-0 flex-1 flex-col transition-opacity ${loading ? "opacity-60" : ""}`}
      >
        <div className="flex items-center justify-between px-5 pb-1 text-xs text-stone-500">
          <span>{data ? t("patientCount")(total) : loading ? t("loadingPatients") : ""}</span>
          {data && total > 0 && <span>{t("patientRange")(from, to, total)}</span>}
        </div>

        {deleteFailed && (
          <p className="mx-4 mt-2 rounded-[4px] bg-red-50 px-3 py-2 text-xs text-red-700">
            {t("deletePatientFailed")}
          </p>
        )}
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
              return (
                <li key={patient.case_id}>
                  <div
                    className={`flex items-center gap-1 rounded-[4px] border py-0.5 pl-2 pr-1.5 transition ${
                      active
                        ? "border-stone-300 bg-stone-100"
                        : "border-transparent hover:bg-stone-50"
                    }`}
                  >
                    <button
                      type="button"
                      disabled={selectBusy}
                      onClick={() => pick(patient.case_id)}
                      aria-current={active ? "true" : undefined}
                      className="flex min-w-0 flex-1 items-center gap-3 py-2 text-left focus:outline-none focus:ring-2 focus:ring-stone-900/20 disabled:cursor-wait disabled:opacity-60"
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
                        <span className="mt-0.5 block truncate text-xs text-stone-500">
                          {[
                            patient.age !== null ? t("ageYears")(patient.age) : null,
                            patient.sex === "male"
                              ? t("male")
                              : patient.sex === "female"
                                ? t("female")
                                : null,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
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
                            {/* One line per scored model, embedding first; the placeholder scorer keeps the old wording. */}
                            {patient.risks.map((risk) => {
                              const named = modelTerms[locale][risk.model];
                              return (
                                <span
                                  key={risk.model}
                                  className="block text-stone-700"
                                  title={named?.description}
                                >
                                  {risk.model === "mock" || !named ? (
                                    t("riskShort")(formatPercent(risk.score))
                                  ) : (
                                    <>
                                      <span className="text-stone-400">{named.label}</span>{" "}
                                      <span className="font-mono font-medium">
                                        {formatPercent(risk.score)}
                                      </span>
                                    </>
                                  )}
                                </span>
                              );
                            })}
                          </>
                        )}
                      </span>
                    </button>
                    <button
                      type="button"
                      disabled={deleteBusyId !== null || selectBusy}
                      onClick={() => confirmDelete(patient)}
                      title={t("deletePatient")}
                      aria-label={`${t("deletePatient")}: ${displayName(patient)}`}
                      className="shrink-0 rounded-[4px] p-1.5 text-stone-300 transition hover:bg-red-50 hover:text-red-700 focus:outline-none focus:ring-2 focus:ring-red-600/20 disabled:cursor-wait disabled:opacity-40"
                    >
                      {deleteBusyId === patient.case_id ? (
                        <span className="block w-4 text-center text-xs text-stone-400">…</span>
                      ) : (
                        <svg
                          xmlns="http://www.w3.org/2000/svg"
                          fill="none"
                          viewBox="0 0 24 24"
                          strokeWidth={1.5}
                          stroke="currentColor"
                          aria-hidden="true"
                          className="h-4 w-4"
                        >
                          <path
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            d="M14.74 9l-.346 9m-4.788 0L9.26 9m9.968-3.21c.342.052.682.107 1.022.166m-1.022-.165L18.16 19.673a2.25 2.25 0 01-2.244 2.077H8.084a2.25 2.25 0 01-2.244-2.077L4.772 5.79m14.456 0a48.108 48.108 0 00-3.478-.397m-12 .562c.34-.059.68-.114 1.022-.165m0 0a48.11 48.11 0 013.478-.397m7.5 0v-.916c0-1.434-1.126-2.592-2.574-2.592h-2.852c-1.448 0-2.574 1.158-2.574 2.592v.916m7.5 0a48.667 48.667 0 00-7.5 0"
                          />
                        </svg>
                      )}
                    </button>
                  </div>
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
