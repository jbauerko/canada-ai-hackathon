"use client";

/**
 * "Add information": a slim bar with the "+ Add information" button that
 * opens the entry form in a modal dialog. Appends a new entry (visit / lab /
 * diagnostic) to the case; the whole profile refreshes after the backend
 * re-extracts factors and re-assesses risk. A shared DictationBlock records
 * or uploads audio and a shared PhotoBlock attaches or captures a photo of
 * an ECG printout / lab report; both transcribe into the content field —
 * the clinician reviews and edits before the entry is committed
 * (human-in-the-loop, never auto-submitted). Closing the dialog stops any
 * live recording and drops the take (see the blocks' cleanup).
 */

import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { AddEntryRequest, AddEntryType } from "@/lib/types";
import { entryTypeTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { DictationBlock } from "@/components/DictationBlock";
import { PhotoBlock } from "@/components/PhotoBlock";

const TYPE_OPTIONS: AddEntryType[] = ["visit", "lab", "diagnostic"];

export function AddEntrySection({
  onAdd,
  busy,
}: {
  /** Resolves true when the entry was added; false (or a throw) keeps the dialog open. */
  onAdd: (request: AddEntryRequest) => Promise<boolean>;
  busy: boolean;
}) {
  const { locale, t } = useI18n();
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<AddEntryType>("visit");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const closeDialog = useCallback(() => {
    if (busy || submitting) return; // don't abandon an in-flight add
    setOpen(false);
  }, [busy, submitting]);

  // While the dialog is open: Escape closes it and the page behind stops
  // scrolling (the modal itself scrolls when content is tall).
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeDialog();
    };
    window.addEventListener("keydown", onKeyDown);
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [open, closeDialog]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedContent = content.trim();
    if (!trimmedTitle || !trimmedContent || busy || submitting) return;
    setSubmitting(true);
    let added = false;
    try {
      added = await onAdd({ type, title: trimmedTitle, content: trimmedContent });
    } finally {
      setSubmitting(false);
    }
    if (!added) return; // error shown by the page; keep the dialog as-is for a retry
    // Success: reset the fields and collapse back to the "+ Add information"
    // button. Unmounting the dialog also stops any recording and drops the
    // dictation take.
    setType("visit");
    setTitle("");
    setContent("");
    setOpen(false);
  }

  const inputClass =
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20";

  if (!open) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">{t("addInfoTitle")}</h2>
            <p className="mt-0.5 text-sm text-slate-500">{t("addInfoIntro")}</p>
          </div>
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="rounded-lg border border-teal-600 px-4 py-2 text-sm font-semibold text-teal-700 transition hover:bg-teal-50"
          >
            {t("addInfoButton")}
          </button>
        </div>
      </section>
    );
  }

  return (
    <>
      {/* Backdrop: click to close */}
      <div
        className="fixed inset-0 z-40 bg-slate-900/40"
        onClick={closeDialog}
        aria-hidden="true"
      />
      {/* Centered dialog */}
      <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
        <section
          role="dialog"
          aria-modal="true"
          aria-label={t("addInfoTitle")}
          className="max-h-[90dvh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-xl"
        >
          <h2 className="text-base font-semibold text-slate-900">{t("addInfoTitle")}</h2>
          <form onSubmit={handleSubmit} className="mt-4 space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block">
                <span className="mb-1 block text-sm font-medium text-slate-700">
                  {t("typeLabel")}
                </span>
                <select
                  value={type}
                  onChange={(e) => setType(e.target.value as AddEntryType)}
                  className={inputClass}
                >
                  {TYPE_OPTIONS.map((option) => (
                    <option key={option} value={option}>
                      {entryTypeTerms[locale][option] ?? option}
                    </option>
                  ))}
                </select>
              </label>
              <label className="block">
                <span className="mb-1 block text-sm font-medium text-slate-700">
                  {t("titleLabel")} <span className="text-red-600">*</span>
                </span>
                <input
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={t("titlePlaceholder")}
                  className={inputClass}
                  required
                  autoFocus
                />
              </label>
            </div>

            {/* Dictation: record or upload audio → transcript fills the content field. */}
            <DictationBlock
              onTranscribed={(text) =>
                setContent((prev) => (prev.trim() ? `${prev}\n\n${text}` : text))
              }
              disabled={busy || submitting}
            />

            {/* Photo intake: attach or capture an ECG/lab photo → transcription
                fills the content field the same way. */}
            <PhotoBlock
              onTranscribed={(text) =>
                setContent((prev) => (prev.trim() ? `${prev}\n\n${text}` : text))
              }
              disabled={busy || submitting}
            />

            <label className="block">
              <span className="mb-1 block text-sm font-medium text-slate-700">
                {t("contentLabel")} <span className="text-red-600">*</span>
              </span>
              <textarea
                value={content}
                onChange={(e) => setContent(e.target.value)}
                rows={4}
                placeholder={t("contentPlaceholder")}
                className={inputClass}
                required
              />
            </label>
            <div className="flex gap-3">
              <button
                type="submit"
                disabled={busy || submitting}
                className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                {busy || submitting ? t("adding") : t("addToProfile")}
              </button>
              <button
                type="button"
                onClick={closeDialog}
                disabled={busy || submitting}
                className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {t("cancel")}
              </button>
            </div>
          </form>
        </section>
      </div>
    </>
  );
}
