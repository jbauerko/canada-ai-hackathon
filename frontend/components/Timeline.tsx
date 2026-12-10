"use client";

/**
 * Timeline of information entries, oldest first (the contract guarantees the
 * entries array is ordered oldest → newest, and the profile grows over time).
 * Each entry shows a color-coded type badge, title, timestamp, and content.
 */

import type { Entry } from "@/lib/types";
import { SectionCard, TypeBadge, formatTimestamp } from "./ui";

export function Timeline({ entries }: { entries: Entry[] }) {
  return (
    <SectionCard
      title="Timeline"
      subtitle="Oldest first — the profile grows as new information arrives"
    >
      <ol className="relative space-y-6 border-l-2 border-slate-200 pl-6">
        {entries.map((entry) => (
          <li key={entry.entry_id} className="relative">
            <span className="absolute -left-[31px] top-1.5 h-3 w-3 rounded-full border-2 border-white bg-teal-500" />
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
              <TypeBadge type={entry.type} />
              <h3 className="text-sm font-semibold text-slate-900">{entry.title}</h3>
              <time className="text-xs text-slate-400" dateTime={entry.created_at}>
                {formatTimestamp(entry.created_at)}
              </time>
            </div>
            <p className="mt-1.5 whitespace-pre-wrap text-sm leading-relaxed text-slate-600">
              {entry.content}
            </p>
          </li>
        ))}
      </ol>
    </SectionCard>
  );
}
