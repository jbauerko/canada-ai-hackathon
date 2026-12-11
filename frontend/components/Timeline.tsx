"use client";

/**
 * Timeline of information entries, oldest first (the contract guarantees the
 * entries array is ordered oldest → newest, and the profile grows over time).
 * Each row shows a mono timestamp, a type stamp, the title, and — when the
 * backend detected the note's language — its name. The header row of every
 * entry stays visible so the entries are scannable at a glance; each entry's
 * note content is collapsible (native <details>) so the page stays compact.
 * Content shows its translation when one is available; the canonical note
 * text is the source of truth.
 */

import type { Entry } from "@/lib/types";
import { entryTypeTerms, isLocale, languageNames } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { ChartSection, Stamp } from "./chart";
import { formatTimestamp } from "./ui";

export function Timeline({
  entries,
  translations = {},
}: {
  entries: Entry[];
  /** Source-text → translated-text map for entry contents (presentation only). */
  translations?: Record<string, string>;
}) {
  const { locale, t } = useI18n();
  return (
    <ChartSection label={t("timelineTitle")} note={t("timelineSubtitle")} className="flex-1 min-h-0">
      <ul className="space-y-3">
        {entries.map((entry) => {
          const languageName =
            entry.language != null
              ? isLocale(entry.language)
                ? languageNames[entry.language]
                : entry.language
              : null;
          return (
            <li key={entry.entry_id} className="animate-timeline-in motion-reduce:animate-none">
              <details className="group">
                <summary className="flex cursor-pointer list-none flex-wrap items-baseline gap-x-3 gap-y-1 [&::-webkit-details-marker]:hidden">
                  <time
                    className="font-mono text-[11px] text-stone-400"
                    dateTime={entry.recorded_at ?? entry.created_at}
                  >
                    {formatTimestamp(entry.recorded_at ?? entry.created_at, locale)}
                  </time>
                  <Stamp tone="ink">{entryTypeTerms[locale][entry.type] ?? entry.type}</Stamp>
                  <h3 className="text-sm font-semibold text-stone-900">{entry.title}</h3>
                  {languageName && (
                    <span
                      className="font-mono text-[10px] uppercase tracking-wide text-stone-400"
                      title={t("entryLanguage")(languageName)}
                    >
                      {languageName}
                    </span>
                  )}
                  <span
                    aria-hidden="true"
                    className="ml-auto text-xs text-stone-400 transition-transform group-open:rotate-90"
                  >
                    ▸
                  </span>
                </summary>
                <p className="mt-1.5 whitespace-pre-wrap text-sm leading-relaxed text-stone-600">
                  {translations[entry.content] ?? entry.content}
                </p>
              </details>
            </li>
          );
        })}
      </ul>
    </ChartSection>
  );
}
