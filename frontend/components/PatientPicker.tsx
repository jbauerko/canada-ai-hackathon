"use client";

/**
 * Searchable, paged list of saved patients (contract: GET /patients).
 * Typing waits briefly before querying; changing the query returns to page 1.
 * Picking a row hands its case id to the parent, which loads the full case.
 *
 * The list is fetched in an effect and stored together with the query it answers,
 * so "loading" is derived (stored key !== wanted key) and no state is set
 * synchronously inside the effect. The previous page stays visible, dimmed,
 * while the next one loads.
 */

import { useEffect, useState } from "react";
import { listPatients } from "@/lib/api";
import type { PatientList, PatientSummary } from "@/lib/types";
import { useI18n } from "@/lib/i18n";
import { modelTerms } from "@/lib/i18n/terms";
import { formatPercent } from "./ui";

const PAGE_SIZE = 20;
const SEARCH_DELAY_MS = 300;

type Loaded = { key: string; data: PatientList } | { key: string; error: true };

function displayName(patient: PatientSummary, unnamed: string): string {
  return patient.name ?? unnamed;
}

export function PatientPicker({
  onSelect,
  busy,
  onListed,
}: {
  /** Called with the case id of the chosen patient. */
  onSelect: (caseId: string) => void;
  /** True while the parent is loading the chosen patient; disables the list. */
  busy: boolean;
  /** Called after each list response, so the parent can reflect mock-adapter use. Must be referentially stable
   *  (useCallback): it is an effect dependency, so a new function each render would refetch in a loop. */
  onListed?: () => void;
}) {
  const { locale, t } = useI18n();
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);

  const key = `${query}|${offset}`;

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

  return (
    <div className="mx-auto w-full max-w-3xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <p className="mb-4 text-sm text-slate-500">{t("selectIntro")}</p>

      <label className="block">
        <span className="sr-only">{t("searchLabel")}</span>
        <input
          type="search"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={t("searchPlaceholder")}
          maxLength={100}
          className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20"
        />
      </label>

      <div className="mt-3 flex items-center justify-between text-xs text-slate-500">
        <span>{data ? t("patientCount")(total) : loading ? t("loadingPatients") : ""}</span>
        {data && total > 0 && <span>{t("patientRange")(from, to, total)}</span>}
      </div>

      {failed ? (
        <p className="mt-6 rounded-lg bg-red-50 px-4 py-3 text-sm text-red-700">
          {t("patientListError")}
        </p>
      ) : data && data.items.length === 0 && !loading ? (
        <p className="py-12 text-center text-sm text-slate-400">
          {query ? t("noPatientsFound") : t("noPatientsYet")}
        </p>
      ) : (
        <ul
          className={`mt-2 divide-y divide-slate-100 transition-opacity ${loading ? "opacity-50" : ""}`}
          aria-busy={loading}
        >
          {(data?.items ?? []).map((patient) => (
            <li key={patient.case_id}>
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setChosen(patient.case_id);
                  onSelect(patient.case_id);
                }}
                className="flex w-full items-center gap-4 rounded-lg px-3 py-3 text-left transition hover:bg-teal-50 focus:bg-teal-50 focus:outline-none disabled:cursor-wait disabled:opacity-60"
              >
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-teal-100 text-sm font-semibold text-teal-700">
                  {displayName(patient, t("unnamedPatient")).charAt(0).toUpperCase()}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="truncate text-sm font-semibold text-slate-900">
                      {displayName(patient, t("unnamedPatient"))}
                    </span>
                    {patient.source !== "app" && (
                      <span
                        className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-slate-500"
                        title={patient.source}
                      >
                        {t("syntheticBadge")}
                      </span>
                    )}
                  </span>
                  {patient.summary && (
                    <span className="mt-0.5 block truncate text-xs text-slate-500">
                      {patient.summary}
                    </span>
                  )}
                </span>
                <span className="shrink-0 text-right text-xs text-slate-500">
                  {chosen === patient.case_id && busy ? (
                    <span className="font-medium text-teal-700">{t("openingPatient")}</span>
                  ) : (
                    <>
                      <span className="block">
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
                      <span className="block text-slate-400">
                        {patient.hospital_num !== null ? t("hospitalLabel")(patient.hospital_num) : null}
                      </span>
                      <span className="block">
                        {patient.risks.map((risk, index) => {
                          const named = modelTerms[locale][risk.model];
                          return (
                            <span key={risk.model} title={named?.description}>
                              {index > 0 && <span className="text-slate-300"> · </span>}
                              <span className="text-slate-400">
                                {risk.model === "mock" ? t("mockModelBadge") : (named?.label ?? risk.model)}
                              </span>{" "}
                              <span className="font-medium text-slate-700">{formatPercent(risk.score)}</span>
                            </span>
                          );
                        })}
                      </span>
                    </>
                  )}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {data && total > PAGE_SIZE && (
        <div className="mt-4 flex items-center justify-between">
          <button
            type="button"
            onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}
            disabled={offset === 0 || loading}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {t("previousPage")}
          </button>
          <button
            type="button"
            onClick={() => setOffset(offset + PAGE_SIZE)}
            disabled={offset + PAGE_SIZE >= total || loading}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {t("nextPage")}
          </button>
        </div>
      )}
    </div>
  );
}
