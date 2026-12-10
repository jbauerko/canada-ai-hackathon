"use client";

/**
 * Timeline of information entries, oldest first (the contract guarantees the
 * entries array is ordered oldest → newest, and the profile grows over time).
 * Each entry shows a color-coded type badge, title, timestamp, content, and
 * — when the backend detected the note's language — a badge with the
 * language's name. Content shows its translation when one is available;
 * the canonical note text is the source of truth.
 */

import type { Entry } from "@/lib/types";
import { isLocale, languageNames } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { SectionCard, TypeBadge, formatTimestamp } from "./ui";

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
    <SectionCard title={t("timelineTitle")} subtitle={t("timelineSubtitle")}>
      <ol className="relative space-y-6 border-l-2 border-slate-200 pl-6">
        {entries.map((entry) => {
          const languageName =
            entry.language != null
              ? isLocale(entry.language)
                ? languageNames[entry.language]
                : entry.language
              : null;
          return (
          <li key={entry.entry_id} className="relative">
            <span className="absolute -left-[31px] top-1.5 h-3 w-3 rounded-full border-2 border-white bg-teal-500" />
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              <TypeBadge type={entry.type} />
              <h3 className="text-sm font-semibold text-slate-900">{entry.title}</h3>
              <time className="text-xs text-slate-400" dateTime={entry.created_at}>
                {formatTimestamp(entry.created_at, locale)}
              </time>
              {languageName && (
                <span
                  className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600"
                  title={t("entryLanguage")(languageName)}
                >
                  {languageName}
                </span>
              )}
            </div>
            <p className="mt-1.5 whitespace-pre-wrap text-sm leading-relaxed text-slate-600">
              {translations[entry.content] ?? entry.content}
            </p>
          </li>
          );
        })}
      </ol>
    </SectionCard>
  );
}
