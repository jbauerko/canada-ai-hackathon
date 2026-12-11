"use client";

/**
 * DESIGN MOCK (/preview): the "Patient resources" document — the patient's
 * chart entries as a filterable record (newest first) with ruled rows, plus
 * the add-resource form whose per-type templates prefill the note for this
 * patient. Types carry ink stamps (chart labels), not colored pills.
 *
 * English-only by design for layout review — deliberately no useI18n here.
 */

import { useState, type FormEvent } from "react";
import type { AddEntryRequest, AddEntryType, Entry, EntryType, PatientProfile } from "@/lib/types";
import { RESOURCE_TEMPLATES } from "@/lib/preview-data";
import { ChartSection, Stamp } from "./chart";

// TODO(i18n): English-only strings for the design mock. The production
// rebuild wires every user-facing string in this file (filters, buttons,
// empty state, form labels) into lib/i18n (en/fr/hi/pa).
type ResourceFilter = "all" | AddEntryType;

const FILTERS: { key: ResourceFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "visit", label: "Visits" },
  { key: "lab", label: "Lab results" },
  { key: "diagnostic", label: "Diagnostics" },
];

const TEMPLATE_TYPES: AddEntryType[] = ["visit", "lab", "diagnostic"];

/** Chart-stamp labels for entry types (replaces the live app's pastel pills). */
const TYPE_STAMPS: Record<EntryType, string> = {
  intake: "Intake",
  visit: "Visit",
  lab: "Lab",
  diagnostic: "Diagnostic",
};

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

// Squared inputs with warm hairlines, matched to the printed-chart direction.
const inputClass =
  "w-full rounded-md border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-300 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/10";

export function ResourcesSection({
  entries,
  profile,
  onAdd,
}: {
  entries: Entry[];
  profile: PatientProfile;
  onAdd: (request: AddEntryRequest) => void;
}) {
  const [activeFilter, setActiveFilter] = useState<ResourceFilter>("all");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const [formOpen, setFormOpen] = useState(false);
  const [type, setType] = useState<AddEntryType | null>(null);
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");

  // The contract delivers entries oldest → newest; display newest first.
  const visible = entries
    .filter((entry) => activeFilter === "all" || entry.type === activeFilter)
    .reverse();

  function toggleExpanded(entryId: string) {
    setExpanded((prev) => ({ ...prev, [entryId]: !prev[entryId] }));
  }

  /** Selecting a type immediately prefills title + content for this patient. */
  function selectTemplate(next: AddEntryType) {
    const template = RESOURCE_TEMPLATES[next];
    setType(next);
    setTitle(template.title);
    setContent(template.buildContent(profile));
  }

  function resetForm() {
    setType(null);
    setTitle("");
    setContent("");
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (type === null) return;
    const trimmedTitle = title.trim();
    const trimmedContent = content.trim();
    if (!trimmedTitle || !trimmedContent) return;
    onAdd({ type, title: trimmedTitle, content: trimmedContent });
    setFormOpen(false);
    resetForm();
  }

  function handleCancel() {
    setFormOpen(false);
    resetForm();
  }

  const canSubmit = type !== null && title.trim() !== "" && content.trim() !== "";

  return (
    <ChartSection label="Patient resources">
      {/* Filter tabs: squared, ink fill when active. */}
      <div className="flex flex-wrap gap-2">
        {FILTERS.map((filter) => {
          const active = activeFilter === filter.key;
          return (
            <button
              key={filter.key}
              type="button"
              onClick={() => setActiveFilter(filter.key)}
              aria-pressed={active}
              className={`rounded-[4px] border px-2.5 py-1 text-xs font-medium transition ${
                active
                  ? "border-stone-900 bg-stone-900 text-white"
                  : "border-stone-300 text-stone-600 hover:border-stone-900 hover:text-stone-900"
              }`}
            >
              {filter.label}
            </button>
          );
        })}
      </div>

      {/* Entry list, newest first */}
      {visible.length === 0 ? (
        <p className="mt-5 text-sm text-stone-400">No resources of this type yet.</p>
      ) : (
        <ol className="mt-5 divide-y divide-stone-100">
          {visible.map((entry) => {
            const isExpanded = expanded[entry.entry_id] === true;
            return (
              <li key={entry.entry_id} className="py-3 first:pt-0 last:pb-0">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                  <Stamp>{TYPE_STAMPS[entry.type]}</Stamp>
                  <h3 className="text-sm font-semibold text-stone-900">{entry.title}</h3>
                  <time className="font-mono text-xs text-stone-400" dateTime={entry.created_at}>
                    {formatTimestamp(entry.created_at)}
                  </time>
                </div>
                <p
                  className={`mt-1.5 whitespace-pre-wrap text-sm text-stone-600 ${
                    isExpanded ? "" : "line-clamp-3"
                  }`}
                >
                  {entry.content}
                </p>
                <button
                  type="button"
                  onClick={() => toggleExpanded(entry.entry_id)}
                  className="mt-1 text-xs font-medium text-stone-500 underline decoration-stone-300 underline-offset-2 transition hover:text-stone-900"
                >
                  {isExpanded ? "Show less" : "Show more"}
                </button>
              </li>
            );
          })}
        </ol>
      )}

      {/* Add-resource block */}
      <div className="mt-5 border-t border-stone-200 pt-4">
        <button
          type="button"
          onClick={() => setFormOpen((open) => !open)}
          aria-expanded={formOpen}
          className="rounded-[4px] bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-700"
        >
          Add resource
        </button>

        {formOpen && (
          <form onSubmit={handleSubmit} className="mt-4 space-y-4">
            {/* TODO(production): the dictation block from AddEntrySection.tsx
                (record / upload audio → auto-transcript into the content
                field) ports over here in the production rebuild. */}
            <div>
              <span className="mb-1.5 block text-sm font-medium text-stone-700">Type</span>
              <div className="flex flex-wrap gap-2">
                {TEMPLATE_TYPES.map((option) => {
                  const active = type === option;
                  return (
                    <button
                      key={option}
                      type="button"
                      onClick={() => selectTemplate(option)}
                      aria-pressed={active}
                      className={`rounded-[4px] border px-2.5 py-1 text-xs font-medium transition ${
                        active
                          ? "border-stone-900 bg-stone-900 text-white"
                          : "border-stone-300 text-stone-600 hover:border-stone-900 hover:text-stone-900"
                      }`}
                    >
                      {RESOURCE_TEMPLATES[option].label}
                    </button>
                  );
                })}
              </div>
            </div>

            <label className="block">
              <span className="mb-1 block text-sm font-medium text-stone-700">
                Title <span className="text-red-700">*</span>
              </span>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className={inputClass}
                required
              />
            </label>

            <label className="block">
              <span className="mb-1 block text-sm font-medium text-stone-700">
                Content <span className="text-red-700">*</span>
              </span>
              <textarea
                value={content}
                onChange={(e) => setContent(e.target.value)}
                rows={5}
                className={inputClass}
                required
              />
            </label>

            <div className="flex gap-3">
              <button
                type="submit"
                disabled={!canSubmit}
                className="rounded-[4px] bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-700 disabled:cursor-not-allowed disabled:border-stone-300 disabled:bg-stone-200 disabled:text-stone-400"
              >
                Add to record
              </button>
              <button
                type="button"
                onClick={handleCancel}
                className="rounded-[4px] px-4 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100"
              >
                Cancel
              </button>
            </div>
          </form>
        )}
      </div>
    </ChartSection>
  );
}
