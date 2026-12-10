"use client";

/**
 * "Add information" form: appends a new entry (visit / lab / diagnostic) to the
 * case. The whole profile refreshes after the backend re-extracts factors and
 * re-assesses risk.
 */

import { useState, type FormEvent } from "react";
import type { AddEntryRequest, AddEntryType } from "@/lib/types";

const TYPE_OPTIONS: { value: AddEntryType; label: string }[] = [
  { value: "visit", label: "Visit" },
  { value: "lab", label: "Lab test" },
  { value: "diagnostic", label: "Diagnostic" },
];

export function AddEntrySection({
  onAdd,
  busy,
}: {
  onAdd: (request: AddEntryRequest) => void;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<AddEntryType>("visit");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedContent = content.trim();
    if (!trimmedTitle || !trimmedContent || busy) return;
    onAdd({ type, title: trimmedTitle, content: trimmedContent });
  }

  const inputClass =
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20";

  if (!open) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Add information</h2>
            <p className="mt-0.5 text-sm text-slate-500">
              A new visit, lab test, or diagnostic grows the timeline and refreshes the risk
              assessment.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="rounded-lg border border-teal-600 px-4 py-2 text-sm font-semibold text-teal-700 transition hover:bg-teal-50"
          >
            + Add information
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-base font-semibold text-slate-900">Add information</h2>
      <form onSubmit={handleSubmit} className="mt-4 space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">Type</span>
            <select
              value={type}
              onChange={(e) => setType(e.target.value as AddEntryType)}
              className={inputClass}
            >
              {TYPE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">
              Title <span className="text-red-600">*</span>
            </span>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Cardiology follow-up"
              className={inputClass}
              required
            />
          </label>
        </div>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">
            Content <span className="text-red-600">*</span>
          </span>
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={4}
            placeholder="The note text — findings, results, observations…"
            className={inputClass}
            required
          />
        </label>
        <div className="flex gap-3">
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {busy ? "Adding…" : "Add to profile"}
          </button>
          <button
            type="button"
            onClick={() => setOpen(false)}
            disabled={busy}
            className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
