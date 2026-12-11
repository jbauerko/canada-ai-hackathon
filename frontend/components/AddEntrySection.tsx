"use client";

/**
 * "Add information": a slim bar with the "+ Add information" button that
 * opens the entry form in a modal dialog. The form mirrors the intake UI —
 * history sections (reason, HPI, PMH, medications, allergies, social,
 * family) pre-filled from the patient's intake note — plus the structured
 * measurements a follow-up note adds: vital signs, lab results, ECG
 * findings, and a free-text box. Pasting, dictating, or photographing an
 * ECG printout / lab report fills the draft fields (the shared
 * DictationBlock and PhotoBlock transcripts run through POST
 * /entry-parse); the leftover stays in the free-text box. On success the
 * dialog closes, resetting to the pre-filled baseline; unmounting stops
 * any live dictation.
 */

import { useCallback, useEffect, useMemo, useRef, useState, type ClipboardEvent, type FormEvent } from "react";
import type { AddEntryRequest, AddEntryType } from "@/lib/types";
import { parseEntryNote } from "@/lib/api";
import { entryTypeTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { DictationBlock } from "@/components/DictationBlock";
import { PhotoBlock } from "@/components/PhotoBlock";

const TYPE_OPTIONS: AddEntryType[] = ["visit", "lab", "diagnostic"];

/** The history sections the intake form assembled (keys of the prefill). */
interface HistoryPrefill {
  reason: string;
  hpi: string;
  pmh: string;
  meds: string;
  allergies: string;
  social: string;
  family: string;
}

/** Reverse the intake-note assembly: pull known sections out of the intake
 * entry's content so this form starts pre-filled with the patient's
 * baseline history. Unknown or absent sections stay empty. */
function parseIntakeSections(content: string): HistoryPrefill {
  const prefill: HistoryPrefill = {
    reason: "",
    hpi: "",
    pmh: "",
    meds: "",
    allergies: "",
    social: "",
    family: "",
  };
  const stripBullets = (text: string): string =>
    text
      .split("\n")
      .map((line) => line.trim().replace(/^-\s*/, ""))
      .filter(Boolean)
      .join("\n");
  for (const chunk of content.split("\n\n")) {
    const [firstLine, ...rest] = chunk.split("\n");
    const match = firstLine?.match(/^([A-Za-z ]+?):\s*(.*)$/);
    if (!match) continue;
    const inline = match[2].trim();
    const body = stripBullets(rest.join("\n"));
    switch (match[1]) {
      case "Reason for admission":
        prefill.reason = inline;
        break;
      case "History of presenting illness":
        prefill.hpi = inline;
        break;
      case "Past medical history":
        prefill.pmh = body;
        break;
      case "Home medications":
        prefill.meds = body;
        break;
      case "Allergies":
        prefill.allergies = inline;
        break;
      case "Social history":
        prefill.social = inline;
        break;
      case "Family history":
        prefill.family = inline;
        break;
    }
  }
  return prefill;
}

/** Split a textarea's lines into trimmed, non-empty items. */
function toLines(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

function appendNew(current: string, additions: string[]): string {
  const known = new Set(toLines(current).map((line) => line.toLowerCase()));
  const fresh = additions.map((line) => line.trim()).filter((line) => {
    const key = line.toLowerCase();
    if (!key || known.has(key)) return false;
    known.add(key);
    return true;
  });
  return fresh.length ? [...(current.trim() ? [current.trim()] : []), ...fresh].join("\n") : current;
}

export function AddEntrySection({
  onAdd,
  busy,
  intakeContent = "",
  slim = false,
}: {
  /** Resolves true when the entry was added; false (or a throw) keeps the dialog open. */
  onAdd: (request: AddEntryRequest) => Promise<boolean>;
  busy: boolean;
  /** Button-only closed state: for strips where the bar form takes too much space. */
  slim?: boolean;
  /** The intake entry's content; its sections pre-fill this form. */
  intakeContent?: string;
}) {
  const { locale, t } = useI18n();
  const prefill = useMemo(() => parseIntakeSections(intakeContent), [intakeContent]);
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<AddEntryType>("visit");
  const [title, setTitle] = useState("");
  const [reason, setReason] = useState(prefill.reason);
  const [hpi, setHpi] = useState(prefill.hpi);
  const [pmh, setPmh] = useState(prefill.pmh);
  const [meds, setMeds] = useState(prefill.meds);
  const [allergies, setAllergies] = useState(prefill.allergies);
  const [social, setSocial] = useState(prefill.social);
  const [family, setFamily] = useState(prefill.family);
  const [bp, setBp] = useState("");
  const [hr, setHr] = useState("");
  const [rr, setRr] = useState("");
  const [temp, setTemp] = useState("");
  const [spo2, setSpo2] = useState("");
  const [labs, setLabs] = useState("");
  const [ecg, setEcg] = useState("");
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [dictating, setDictating] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const parseRequest = useRef<AbortController | null>(null);

  const closeDialog = useCallback(() => {
    if (busy || submitting) return; // don't abandon an in-flight add
    parseRequest.current?.abort();
    parseRequest.current = null;
    setExtracting(false);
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

  useEffect(() => () => parseRequest.current?.abort(), []);

  /**
   * Fill empty measurements and append new history to the existing draft.
   */
  const applyParsed = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || busy || submitting || parseRequest.current) return;
      const controller = new AbortController();
      parseRequest.current = controller;
      setExtracting(true);
      setExtractError(null);
      try {
        const parsed = await parseEntryNote(trimmed, controller.signal);
        if (controller.signal.aborted) return;
        const fill = (value: string | null | undefined) => (current: string) => current.trim() ? current : value ?? "";
        setTitle(fill(parsed.reason ?? entryTypeTerms[locale][type]));
        setReason(fill(parsed.reason));
        setHpi((current) => appendNew(current, parsed.presenting_illness ? [parsed.presenting_illness] : []));
        setPmh((current) => appendNew(current, parsed.medical_history));
        setMeds((current) => appendNew(current, parsed.medications));
        setAllergies(fill(parsed.allergies));
        setSocial(fill(parsed.social_history));
        setFamily(fill(parsed.family_history));
        setBp(fill(parsed.vitals.blood_pressure));
        setHr(fill(parsed.vitals.heart_rate));
        setRr(fill(parsed.vitals.respiratory_rate));
        setTemp(fill(parsed.vitals.temperature));
        setSpo2(fill(parsed.vitals.spo2));
        setLabs((current) => appendNew(current, parsed.lab_results));
        setEcg((current) => appendNew(current, parsed.ecg_findings ? [parsed.ecg_findings] : []));
        const remaining = parsed.remaining_text.trim();
        if (remaining) setNote((current) => current.trim() ? `${current}\n\n${remaining}` : remaining);
      } catch {
        if (controller.signal.aborted) return;
        setExtractError(t("extractFailed"));
        setNote((prev) => (prev.trim() ? `${prev}\n\n${trimmed}` : trimmed));
      } finally {
        if (parseRequest.current === controller) {
          parseRequest.current = null;
          if (!controller.signal.aborted) setExtracting(false);
        }
      }
    },
    [busy, submitting, locale, type, t],
  );

  /** Paste: parse instead of letting the raw text land (it would duplicate
   * what the fields hold after parsing); the leftover stays in the box. */
  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const pasted = event.clipboardData.getData("text");
    if (!pasted.trim() || busy || submitting || extracting || dictating) return; // normal paste
    event.preventDefault();
    void applyParsed(pasted);
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    if (!trimmedTitle || busy || submitting || extracting || dictating) return;
    const sections: string[] = [];
    if (reason.trim()) sections.push(`Reason for visit: ${reason.trim()}`);
    if (hpi.trim()) sections.push(`History of presenting illness: ${hpi.trim()}`);
    const pmhLines = toLines(pmh);
    if (pmhLines.length > 0) {
      sections.push(`Past medical history:\n${pmhLines.map((l) => `- ${l}`).join("\n")}`);
    }
    const medLines = toLines(meds);
    if (medLines.length > 0) {
      sections.push(`Home medications:\n${medLines.map((l) => `- ${l}`).join("\n")}`);
    }
    if (allergies.trim()) sections.push(`Allergies: ${allergies.trim()}`);
    if (social.trim()) sections.push(`Social history: ${social.trim()}`);
    if (family.trim()) sections.push(`Family history: ${family.trim()}`);
    const vitalParts = [
      bp.trim() ? `Blood pressure ${bp.trim()}` : "",
      hr.trim() ? `Heart rate ${hr.trim()}` : "",
      rr.trim() ? `Respiratory rate ${rr.trim()}` : "",
      temp.trim() ? `Temperature ${temp.trim()}` : "",
      spo2.trim() ? `SpO2 ${spo2.trim()}` : "",
    ].filter(Boolean);
    if (vitalParts.length > 0) sections.push(`Vital signs: ${vitalParts.join(", ")}.`);
    const labLines = toLines(labs);
    if (labLines.length > 0) {
      sections.push(`Laboratory results:\n${labLines.map((l) => `- ${l}`).join("\n")}`);
    }
    if (ecg.trim()) sections.push(`ECG findings: ${ecg.trim()}`);
    if (note.trim()) sections.push(`Other findings:\n${note.trim()}`);
    const content = sections.join("\n\n");
    if (!content) return;
    setSubmitting(true);
    let added = false;
    try {
      added = await onAdd({ type, title: trimmedTitle, content });
    } finally {
      setSubmitting(false);
    }
    if (!added) return; // error shown by the page; keep the dialog as-is
    // Success: reset to the pre-filled baseline (history carries over) and
    // clear the per-entry fields; unmounting the dialog stops dictation.
    setType("visit");
    setTitle("");
    setReason(prefill.reason);
    setHpi(prefill.hpi);
    setPmh(prefill.pmh);
    setMeds(prefill.meds);
    setAllergies(prefill.allergies);
    setSocial(prefill.social);
    setFamily(prefill.family);
    setBp("");
    setHr("");
    setRr("");
    setTemp("");
    setSpo2("");
    setLabs("");
    setEcg("");
    setNote("");
    setOpen(false);
  }

  /** Restore the dialog's original state: the pre-filled baseline history
   * plus empty per-entry fields (vitals, labs, ECG, note). Stays open. */
  function handleReset() {
    setType("visit");
    setTitle("");
    setReason(prefill.reason);
    setHpi(prefill.hpi);
    setPmh(prefill.pmh);
    setMeds(prefill.meds);
    setAllergies(prefill.allergies);
    setSocial(prefill.social);
    setFamily(prefill.family);
    setBp("");
    setHr("");
    setRr("");
    setTemp("");
    setSpo2("");
    setLabs("");
    setEcg("");
    setNote("");
    setExtractError(null);
  }

  const inputClass =
    "w-full rounded-[4px] border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20";
  const fieldLabel = "mb-1 block text-sm font-medium text-stone-700";

  if (!open) {
    if (slim) {
      return (
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="shrink-0 rounded-[4px] border border-stone-900 px-3.5 py-1.5 text-sm font-semibold text-stone-900 transition hover:bg-stone-100"
        >
          {t("addInfoButton")}
        </button>
      );
    }
    return (
      <section className="rounded-md border border-stone-200 bg-white p-6 lg:px-4 lg:py-3">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-stone-900">{t("addInfoTitle")}</h2>
            <p className="mt-0.5 hidden text-sm text-stone-500 lg:block">{t("addInfoIntro")}</p>
          </div>
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="rounded-[4px] border border-stone-900 px-4 py-2 text-sm font-semibold text-stone-900 transition hover:bg-stone-100"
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
        className="fixed inset-0 z-40 bg-stone-900/40"
        onClick={closeDialog}
        aria-hidden="true"
      />
      {/* Centered dialog */}
      <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
        <section
          role="dialog"
          aria-modal="true"
          aria-label={t("addInfoTitle")}
          className="max-h-[90dvh] w-full max-w-2xl overflow-y-auto rounded-md border border-stone-200 bg-white p-6 shadow-xl"
        >
          <h2 className="text-base font-semibold text-stone-900">{t("addInfoTitle")}</h2>
          <form onSubmit={handleSubmit} className="mt-4 space-y-4">
            <PhotoBlock onTranscribed={(text) => void applyParsed(text)} disabled={busy || submitting || extracting || dictating} />
            <DictationBlock onTranscribed={applyParsed} onProcessingChange={setDictating} disabled={busy || submitting || extracting} />
            {extracting && <p role="status" className="text-xs text-stone-700">{t("extractBusy")}</p>}
            {extractError && <p role="status" className="text-xs text-red-600">{extractError}</p>}
            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block">
                <span className={fieldLabel}>{t("typeLabel")}</span>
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
                <span className={fieldLabel}>
                  {t("titleLabel")} <span className="text-red-600">*</span>
                </span>
                <input
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={t("titlePlaceholder")}
                  className={inputClass}
                  required
                />
              </label>
            </div>

            <fieldset>
              <legend className={fieldLabel}>{t("vitalsLabel")}</legend>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
                <input
                  type="text"
                  value={bp}
                  onChange={(e) => setBp(e.target.value)}
                  placeholder={t("bpLabel")}
                  title={t("bpLabel")}
                  className={inputClass}
                />
                <input
                  type="text"
                  value={hr}
                  onChange={(e) => setHr(e.target.value)}
                  placeholder={t("hrLabel")}
                  title={t("hrLabel")}
                  className={inputClass}
                />
                <input
                  type="text"
                  value={rr}
                  onChange={(e) => setRr(e.target.value)}
                  placeholder={t("rrLabel")}
                  title={t("rrLabel")}
                  className={inputClass}
                />
                <input
                  type="text"
                  value={temp}
                  onChange={(e) => setTemp(e.target.value)}
                  placeholder={t("tempLabel")}
                  title={t("tempLabel")}
                  className={inputClass}
                />
                <input
                  type="text"
                  value={spo2}
                  onChange={(e) => setSpo2(e.target.value)}
                  placeholder={t("spo2Label")}
                  title={t("spo2Label")}
                  className={inputClass}
                />
              </div>
            </fieldset>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block">
                <span className={fieldLabel}>{t("labsLabel")}</span>
                <textarea
                  value={labs}
                  onChange={(e) => setLabs(e.target.value)}
                  rows={3}
                  className={inputClass}
                />
              </label>
              <label className="block">
                <span className={fieldLabel}>{t("ecgLabel")}</span>
                <textarea
                  value={ecg}
                  onChange={(e) => setEcg(e.target.value)}
                  rows={3}
                  className={inputClass}
                />
              </label>
            </div>

            <label className="block">
              <span className={fieldLabel}>{t("reasonLabel")}</span>
              <input
                type="text"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                className={inputClass}
              />
            </label>

            <label className="block">
              <span className={fieldLabel}>{t("hpiLabel")}</span>
              <textarea
                value={hpi}
                onChange={(e) => setHpi(e.target.value)}
                rows={3}
                className={inputClass}
              />
            </label>

            <div className="grid gap-4 sm:grid-cols-2">
              <label className="block">
                <span className={fieldLabel}>{t("pmhLabel")}</span>
                <textarea
                  value={pmh}
                  onChange={(e) => setPmh(e.target.value)}
                  rows={4}
                  className={inputClass}
                />
              </label>
              <label className="block">
                <span className={fieldLabel}>{t("medsLabel")}</span>
                <textarea
                  value={meds}
                  onChange={(e) => setMeds(e.target.value)}
                  rows={4}
                  className={inputClass}
                />
              </label>
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <label className="block">
                <span className={fieldLabel}>{t("allergiesLabel")}</span>
                <input
                  type="text"
                  value={allergies}
                  onChange={(e) => setAllergies(e.target.value)}
                  className={inputClass}
                />
              </label>
              <label className="block">
                <span className={fieldLabel}>{t("socialLabel")}</span>
                <input
                  type="text"
                  value={social}
                  onChange={(e) => setSocial(e.target.value)}
                  className={inputClass}
                />
              </label>
              <label className="block">
                <span className={fieldLabel}>{t("familyLabel")}</span>
                <input
                  type="text"
                  value={family}
                  onChange={(e) => setFamily(e.target.value)}
                  className={inputClass}
                />
              </label>
            </div>

            <label className="block">
              <span className={fieldLabel}>{t("intakeNoteLabel")}</span>
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onPaste={handlePaste}
                rows={4}
                placeholder={t("intakeNotePlaceholder")}
                className={inputClass}
              />
            </label>

            <div className="flex gap-3">
              <button
                type="submit"
                disabled={busy || submitting || extracting || dictating}
                className="rounded-[4px] bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-700 disabled:cursor-not-allowed disabled:bg-stone-300"
              >
                {busy || submitting ? t("adding") : t("addToProfile")}
              </button>
              <button
                type="button"
                onClick={closeDialog}
                disabled={busy || submitting}
                className="rounded-[4px] px-4 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {t("cancel")}
              </button>
              <button
                type="button"
                onClick={handleReset}
                disabled={busy || submitting || extracting || dictating}
                className="rounded-[4px] px-4 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {t("resetForm")}
              </button>
            </div>
          </form>
        </section>
      </div>
    </>
  );
}
