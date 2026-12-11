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
import type { AddEntryRequest, AddEntryType, DocumentDraft, DocumentKind, EntryParseResult, ReviewedEvidence, TriageAssessmentInput } from "@/lib/types";
import { parseDocuments, parseEntryNote, saveReviewedEvidence } from "@/lib/api";
import { formatTimestamp } from "@/components/ui";
import { entryTypeTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { DictationBlock } from "@/components/DictationBlock";
import { PhotoBlock } from "@/components/PhotoBlock";

const TYPE_OPTIONS: AddEntryType[] = ["visit", "lab", "diagnostic", "other"];

const ENTRY_TYPE: Record<DocumentKind, AddEntryType> = {
  triage: "visit", history_physical: "visit", medications: "visit", other: "visit",
  laboratory: "lab", troponin: "lab", ecg: "diagnostic", imaging: "diagnostic",
};

/** A lab value or ECG found in a document, offered for saving as model evidence. */
interface EvidenceItem {
  id: string;
  include: boolean;
  disabled: boolean;
  label: string;
  detail: string;
  at: string | null;
  note: string | null;
  payload: ReviewedEvidence | null;
}

interface Reading { id: number; name: string; status: "reading" | "done" | "error"; message: string }

const firstNumber = (text: string) => text.match(/\d+(?:\.\d+)?/)?.[0];

/** The numbers the form's vital-sign strings hold, as a timed triage assessment (null when there are none). */
function vitalsAssessment(at: string | null, bp: string, hr: string, rr: string, temp: string, spo2: string): TriageAssessmentInput | null {
  const pressures = bp.match(/\d+(?:\.\d+)?/g) ?? [];
  const number = (text: string) => (firstNumber(text) === undefined ? undefined : Number(firstNumber(text)));
  const found = {
    systolic_bp: pressures[0] === undefined ? undefined : Number(pressures[0]),
    diastolic_bp: pressures[1] === undefined ? undefined : Number(pressures[1]),
    heart_rate: number(hr), respiratory_rate: number(rr), temperature_c: number(temp), oxygen_saturation: number(spo2),
  };
  const known = Object.fromEntries(Object.entries(found).filter(([key, value]) => value !== undefined && value > 0 &&
    (key !== "oxygen_saturation" || value <= 100)));
  return at && Object.keys(known).length > 0
    ? { assessed_at: at, medical_history: [], medications: [], additional_findings: [], ...known } : null;
}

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
  caseId,
  onAdd,
  onEvidenceSaved,
  busy,
  intakeContent = "",
  slim = false,
}: {
  /** The open patient: documents are read against their record (times, results already on file). */
  caseId: string;
  /** Called after lab or ECG results from documents were saved, so scores and the queue refresh. */
  onEvidenceSaved?: () => void;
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
  const [readings, setReadings] = useState<Reading[]>([]);
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [documentTime, setDocumentTime] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const documentCount = useRef(0);
  const entryAdded = useRef(false);
  const parseRequest = useRef<AbortController | null>(null);
  const readingNow = readings.some((reading) => reading.status === "reading");
  // Only what belongs to the kind of entry is shown: a visit has the full history and vitals, a lab test its results,
  // a diagnostic its findings, and "other" is a single text box.
  const showUpload = type !== "other";
  const showVitals = type === "visit";
  const showHistory = type === "visit";
  const showLabs = type === "visit" || type === "lab";
  const showEcg = type === "visit" || type === "diagnostic";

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

  /** Fill empty scalar fields and append new list items from a parsed note or document. */
  const fillEntry = useCallback((parsed: EntryParseResult) => {
    const fill = (value: string | null | undefined) => (current: string) => current.trim() ? current : value ?? "";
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
    if (remaining) setNote((current) => current.includes(remaining) ? current : current.trim() ? `${current}\n\n${remaining}` : remaining);
  }, []);

  /** One document read by the backend: fill the form, queue its lab and ECG results for the risk model. */
  const applyDocument = useCallback((draft: DocumentDraft) => {
    documentCount.current += 1;
    const count = documentCount.current;
    setTitle(count === 1 ? draft.title : `${count} ${t("docManyTitleText")}`);
    setType((current) => count === 1 || current === ENTRY_TYPE[draft.document_type] ? ENTRY_TYPE[draft.document_type] : "visit");
    if (draft.document_time) setDocumentTime((current) => current && current > draft.document_time! ? current : draft.document_time);
    if (draft.entry) fillEntry(draft.entry);
    else setNote((current) => current.trim() ? `${current}\n\n${draft.source_text}` : draft.source_text);
    const items: EvidenceItem[] = [
      ...draft.labs.map((lab): EvidenceItem => {
        const saveable = lab.collected_at !== null && lab.resulted_at !== null;
        return {
          id: lab.result_id, include: saveable && !lab.already_recorded, disabled: !saveable || lab.already_recorded,
          label: lab.test_name === "High-sensitivity troponin I" ? lab.test_name : lab.test_name,
          detail: `${lab.value} ${lab.unit}`, at: lab.collected_at,
          note: lab.already_recorded ? t("docAlreadyRecorded") : saveable ? null : t("docNoTime"),
          payload: saveable ? { kind: "lab", result_id: lab.result_id, test_name: lab.test_name, value: lab.value,
            collected_at: lab.collected_at!, resulted_at: lab.resulted_at! } : null,
        };
      }),
      ...draft.ecgs.map((ecg, index): EvidenceItem => {
        const saveable = ecg.performed_at !== null;
        return {
          id: `ecg-${ecg.performed_at ?? index}`, include: saveable && !ecg.already_recorded, disabled: !saveable || ecg.already_recorded,
          label: "ECG", detail: Object.values(ecg.findings).join(", "), at: ecg.performed_at,
          note: ecg.already_recorded ? t("docAlreadyRecorded") : saveable ? null : t("docNoTime"),
          payload: saveable ? { kind: "ecg", performed_at: ecg.performed_at!, findings: ecg.findings } : null,
        };
      }),
    ];
    setEvidence((current) => [...current, ...items.filter((item) => !current.some((known) => known.id === item.id))]);
  }, [fillEntry, t]);

  /** Read each chosen file in turn; a combined record yields one result per document inside it. */
  async function readFiles(files: FileList | File[]) {
    const queue = Array.from(files);
    if (!queue.length || busy || submitting) return;
    for (const file of queue) {
      const id = Date.now() + Math.random();
      setReadings((current) => [...current, { id, name: file.name, status: "reading", message: "" }]);
      try {
        const drafts = await parseDocuments(caseId, file);
        drafts.forEach(applyDocument);
        setReadings((current) => current.map((item) => item.id === id
          ? { ...item, status: "done", message: drafts.map((draft) => draft.title).join(" · ") } : item));
      } catch (error) {
        setReadings((current) => current.map((item) => item.id === id
          ? { ...item, status: "error", message: error instanceof Error ? error.message : t("docFailed") } : item));
      }
    }
  }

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
        fillEntry(parsed);
        setTitle((current) => current.trim() ? current : parsed.reason ?? entryTypeTerms[locale][type] ?? "");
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
    if (type === "other" || !pasted.trim() || busy || submitting || extracting || dictating) return; // normal paste
    event.preventDefault();
    void applyParsed(pasted);
  }

  function clearDocuments() {
    setReadings([]);
    setEvidence([]);
    setDocumentTime(null);
    setSaveError(null);
    documentCount.current = 0;
    entryAdded.current = false;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    if (!trimmedTitle || busy || submitting || extracting || dictating || readingNow) return;
    const sections: string[] = [];
    if (type === "other") {
      if (note.trim()) sections.push(note.trim());
    } else {
      if (showHistory) {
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
      }
      if (showVitals) {
        const vitalParts = [
          bp.trim() ? `Blood pressure ${bp.trim()}` : "",
          hr.trim() ? `Heart rate ${hr.trim()}` : "",
          rr.trim() ? `Respiratory rate ${rr.trim()}` : "",
          temp.trim() ? `Temperature ${temp.trim()}` : "",
          spo2.trim() ? `SpO2 ${spo2.trim()}` : "",
        ].filter(Boolean);
        if (vitalParts.length > 0) sections.push(`Vital signs: ${vitalParts.join(", ")}.`);
      }
      if (showLabs) {
        const labLines = toLines(labs);
        if (labLines.length > 0) {
          sections.push(`Laboratory results:\n${labLines.map((l) => `- ${l}`).join("\n")}`);
        }
      }
      if (showEcg && ecg.trim()) sections.push(`ECG findings: ${ecg.trim()}`);
      if (note.trim()) sections.push(`Other findings:\n${note.trim()}`);
    }
    const content = sections.join("\n\n");
    if (!content) return;
    setSubmitting(true);
    setSaveError(null);
    let added = entryAdded.current; // a retry after the note went in saves only the results
    try {
      if (!added) {
        const triage = showVitals ? vitalsAssessment(documentTime, bp, hr, rr, temp, spo2) : null;
        added = await onAdd({ type, title: trimmedTitle, content, ...(triage ? { triage } : {}) });
        entryAdded.current = added;
      }
      if (added) {
        // Results the clinician left checked go to the models in time order, then everything rescores once.
        const chosen = (showUpload ? evidence : []).filter((item) => item.include && !item.disabled && item.payload)
          .sort((a, b) => (a.at ?? "").localeCompare(b.at ?? ""));
        const failed: string[] = [];
        for (const item of chosen) {
          try {
            await saveReviewedEvidence(caseId, item.payload!);
            setEvidence((current) => current.map((known) => known.id === item.id
              ? { ...known, include: false, disabled: true, note: t("docAlreadyRecorded") } : known));
          } catch (error) {
            failed.push(`${item.label} ${item.detail}: ${error instanceof Error ? error.message : ""}`);
          }
        }
        if (chosen.length > failed.length) onEvidenceSaved?.();
        if (failed.length) {
          setSaveError(`${t("docEvidenceFailedText")}: ${failed.join("; ")}`);
          added = false; // keep the dialog open so the failed results can be retried
        }
      }
    } finally {
      setSubmitting(false);
    }
    if (!added) return; // error shown by the page or above; keep the dialog as-is
    entryAdded.current = false;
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
    clearDocuments();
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
    clearDocuments();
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

            {showUpload && (
              <>
            <div
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => { event.preventDefault(); void readFiles(event.dataTransfer.files); }}
              className="rounded-lg border-2 border-dashed border-stone-300 bg-stone-50 p-4"
            >
              <label className="block cursor-pointer">
                <span className="block text-sm font-semibold text-stone-900">{t("docUploadTitle")}</span>
                <span className="mt-1 block text-xs text-stone-600">{t("docUploadHint")}</span>
                <input
                  type="file"
                  multiple
                  accept="application/pdf,image/jpeg,image/png,image/webp"
                  disabled={busy || submitting}
                  className="mt-3 block w-full text-sm text-stone-700 file:mr-3 file:rounded file:border file:border-stone-300 file:bg-white file:px-3 file:py-1.5 disabled:opacity-50"
                  onChange={(event) => {
                    const files = event.target.files ? Array.from(event.target.files) : [];
                    event.target.value = "";
                    void readFiles(files);
                  }}
                />
              </label>
              {readings.length > 0 && (
                <ul className="mt-3 space-y-1 text-xs" aria-live="polite">
                  {readings.map((reading) => (
                    <li key={reading.id} className={reading.status === "error" ? "text-red-700" : "text-stone-700"}>
                      <span className="font-medium">{reading.name}</span>{" "}
                      {reading.status === "reading" ? t("docReading") : `· ${reading.message || t("docFailed")}`}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {evidence.length > 0 && (
              <fieldset className="rounded-lg border border-stone-200 p-3">
                <legend className="px-1 text-sm font-semibold text-stone-900">{t("docEvidenceTitle")}</legend>
                <p className="mb-2 text-xs text-stone-600">{t("docEvidenceHint")}</p>
                <ul className="space-y-1">
                  {evidence.map((item) => (
                    <li key={item.id}>
                      <label className={`flex items-baseline gap-2 text-sm ${item.disabled ? "text-stone-500" : "text-stone-900"}`}>
                        <input
                          type="checkbox"
                          checked={item.include}
                          disabled={item.disabled || submitting}
                          onChange={(event) => setEvidence((current) => current.map((known) =>
                            known.id === item.id ? { ...known, include: event.target.checked } : known))}
                        />
                        <span className="font-medium">{item.label}</span>
                        <span className="tabular-nums">{item.detail}</span>
                        {item.at && <span className="text-xs text-stone-500">{formatTimestamp(item.at, locale)}</span>}
                        {item.note && <span className="text-xs italic text-stone-500">{item.note}</span>}
                      </label>
                    </li>
                  ))}
                </ul>
              </fieldset>
            )}
            <details className="rounded-lg border border-stone-200 px-3 py-2">
              <summary className="cursor-pointer text-sm text-stone-700">{t("docOtherMethods")}</summary>
              <div className="mt-2 space-y-3">
                <PhotoBlock onTranscribed={(text) => void applyParsed(text)} disabled={busy || submitting || extracting || dictating} />
                <DictationBlock onTranscribed={applyParsed} onProcessingChange={setDictating} disabled={busy || submitting || extracting} />
              </div>
            </details>
              </>
            )}
            {extracting && <p role="status" className="text-xs text-stone-700">{t("extractBusy")}</p>}
            {extractError && <p role="status" className="text-xs text-red-600">{extractError}</p>}
            {saveError && <p role="alert" className="text-xs text-red-700">{saveError}</p>}
            {showVitals && (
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
            )}

            {(showLabs || showEcg) && (
            <div className={`grid gap-4 ${showLabs && showEcg ? "sm:grid-cols-2" : ""}`}>
              {showLabs && (
              <label className="block">
                <span className={fieldLabel}>{t("labsLabel")}</span>
                <textarea
                  value={labs}
                  onChange={(e) => setLabs(e.target.value)}
                  rows={3}
                  className={inputClass}
                />
              </label>
              )}
              {showEcg && (
              <label className="block">
                <span className={fieldLabel}>{t("ecgLabel")}</span>
                <textarea
                  value={ecg}
                  onChange={(e) => setEcg(e.target.value)}
                  rows={3}
                  className={inputClass}
                />
              </label>
              )}
            </div>
            )}

            {showHistory && (
              <>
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

              </>
            )}

            <label className="block">
              <span className={fieldLabel}>{type === "other" ? t("otherNoteLabel") : t("intakeNoteLabel")}</span>
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onPaste={handlePaste}
                rows={type === "other" ? 8 : 4}
                placeholder={type === "other" ? t("otherNotePlaceholder") : t("intakeNotePlaceholder")}
                className={inputClass}
              />
            </label>

            <div className="flex gap-3">
              <button
                type="submit"
                disabled={busy || submitting || extracting || dictating || readingNow}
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
