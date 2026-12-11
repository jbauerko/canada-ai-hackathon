"use client";

/**
 * "Add information": a bar with the "+ Add information" button that opens a modal. Documents are the primary route:
 * drop a PDF (or a combined record) and each document inside it becomes its own card — titled from the document, stamped
 * with its own clinical time, with its text divided into the boxes that fit that kind of document (a triage sheet gets
 * vitals, an H&P gets history and examination, a lab report gets results, a chest X-ray gets imaging findings) and its
 * lab and ECG values offered to the risk models. With no document, one manual card shows only the boxes that fit the
 * chosen type (visit, lab test, diagnostic, other). Dictation and photos remain under "other ways". Submitting adds one
 * entry per card, in time order, each stamped with its own time so the patient's timeline matches the record.
 */

import { useCallback, useEffect, useMemo, useRef, useState, type ClipboardEvent, type FormEvent, type ReactNode } from "react";
import type { AddEntryRequest, AddEntryType, DocumentDraft, DocumentKind, EntryParseResult, ReviewedEvidence, TriageAssessmentInput } from "@/lib/types";
import { parseDocuments, parseEntryNote, saveReviewedEvidence } from "@/lib/api";
import { formatTimestamp } from "@/components/ui";
import { entryTypeTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { DictationBlock } from "@/components/DictationBlock";
import { PhotoBlock } from "@/components/PhotoBlock";
import { CaptureOptions } from "@/components/CaptureOptions";
import { FILLING_FIELDS, SkeletonCard } from "@/components/Skeleton";

const TYPE_OPTIONS: AddEntryType[] = ["visit", "lab", "diagnostic", "other"];

const ENTRY_TYPE: Record<DocumentKind, AddEntryType> = {
  triage: "visit", history_physical: "visit", medications: "visit", other: "visit",
  laboratory: "lab", troponin: "lab", ecg: "diagnostic", imaging: "diagnostic",
};

type FieldKey = "reason" | "hpi" | "pmh" | "meds" | "allergies" | "social" | "family"
  | "bp" | "hr" | "rr" | "temp" | "spo2" | "exam" | "labs" | "ecg" | "imaging" | "note";
type Fields = Record<FieldKey, string>;

const EMPTY_FIELDS: Fields = {
  reason: "", hpi: "", pmh: "", meds: "", allergies: "", social: "", family: "",
  bp: "", hr: "", rr: "", temp: "", spo2: "", exam: "", labs: "", ecg: "", imaging: "", note: "",
};

const VITAL_KEYS: FieldKey[] = ["bp", "hr", "rr", "temp", "spo2"];
const HISTORY_KEYS: FieldKey[] = ["reason", "hpi", "pmh", "meds", "allergies", "social", "family"];

/** The boxes that fit each kind of entry or document. A box also shows when it holds text. */
const BY_TYPE: Record<AddEntryType, FieldKey[]> = {
  visit: [...HISTORY_KEYS, ...VITAL_KEYS, "exam", "labs", "ecg", "note"],
  lab: ["labs", "note"],
  diagnostic: ["ecg", "imaging", "note"],
  other: ["note"],
};
const BY_DOCUMENT: Record<DocumentKind, FieldKey[]> = {
  triage: ["reason", "hpi", "allergies", ...VITAL_KEYS, "note"],
  history_physical: [...HISTORY_KEYS, "exam", "note"],
  medications: ["meds", "allergies", "note"],
  laboratory: ["labs", "note"],
  troponin: ["labs", "note"],
  ecg: ["ecg", "note"],
  imaging: ["imaging", "note"],
  other: [...HISTORY_KEYS, ...VITAL_KEYS, "exam", "labs", "ecg", "imaging", "note"],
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

/** One entry being prepared: the manual form, or one document read from an upload. */
interface Draft {
  id: string;
  kind: DocumentKind | "manual";
  type: AddEntryType;
  title: string;
  time: string | null;
  fields: Fields;
  evidence: EvidenceItem[];
  /** Body measurements (weight, height, BMI) lifted out of the text: they belong to the chart's measurements. */
  measures: { label: string; value: string }[];
  added: boolean;
}

interface Reading { id: number; name: string; status: "reading" | "done" | "error"; message: string }

const firstNumber = (text: string) => text.match(/\d+(?:\.\d+)?/)?.[0];

/** The numbers the form's vital-sign strings hold, as a timed triage assessment (null when there are none). */
function vitalsAssessment(at: string | null, bp: string, hr: string, rr: string, temp: string, spo2: string,
  measures: { label: string; value: string }[] = []): TriageAssessmentInput | null {
  const pressures = bp.match(/\d+(?:\.\d+)?/g) ?? [];
  const number = (text: string) => (firstNumber(text) === undefined ? undefined : Number(firstNumber(text)));
  const found = {
    systolic_bp: pressures[0] === undefined ? undefined : Number(pressures[0]),
    diastolic_bp: pressures[1] === undefined ? undefined : Number(pressures[1]),
    heart_rate: number(hr), respiratory_rate: number(rr), temperature_c: number(temp), oxygen_saturation: number(spo2),
  };
  const known = Object.fromEntries(Object.entries(found).filter(([key, value]) => value !== undefined && value > 0 &&
    (key !== "oxygen_saturation" || value <= 100)));
  return at && (Object.keys(known).length > 0 || measures.length > 0)
    ? { assessed_at: at, medical_history: [], medications: [], additional_findings: measures, ...known } : null;
}

/** Pull "Weight 94 kg", "Height 180 cm" and "BMI 32.5 kg/m²" out of a box's text. */
function liftMeasures(note: string): { note: string; measures: { label: string; value: string }[] } {
  const measures: { label: string; value: string }[] = [];
  const pattern = /\b(Weight|Height|BMI)\s*[:\-]?\s*(\d+(?:\.\d+)?\s*(?:kg\/m²|kg\/m2|kg|cm))/gi;
  const rest = note.replace(pattern, (_match, label: string, value: string) => {
    measures.push({ label: label.toUpperCase() === "BMI" ? "BMI" : label[0].toUpperCase() + label.slice(1).toLowerCase(), value: value.trim() });
    return "";
  }).replace(/[ \t]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim();
  return { note: rest, measures };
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

/** Merge a parsed note into a card's boxes: fill empty single-line boxes, append only new list items. */
function mergeParsed(fields: Fields, parsed: EntryParseResult): Fields {
  const fill = (current: string, value: string | null | undefined) => current.trim() ? current : value?.trim() ?? "";
  const remaining = parsed.remaining_text.trim();
  return {
    ...fields,
    reason: fill(fields.reason, parsed.reason),
    hpi: appendNew(fields.hpi, parsed.presenting_illness ? [parsed.presenting_illness] : []),
    pmh: appendNew(fields.pmh, parsed.medical_history),
    meds: appendNew(fields.meds, parsed.medications),
    allergies: fill(fields.allergies, parsed.allergies),
    social: fill(fields.social, parsed.social_history),
    family: fill(fields.family, parsed.family_history),
    bp: fill(fields.bp, parsed.vitals.blood_pressure),
    hr: fill(fields.hr, parsed.vitals.heart_rate),
    rr: fill(fields.rr, parsed.vitals.respiratory_rate),
    temp: fill(fields.temp, parsed.vitals.temperature),
    spo2: fill(fields.spo2, parsed.vitals.spo2),
    exam: fill(fields.exam, parsed.physical_exam),
    labs: appendNew(fields.labs, parsed.lab_results),
    ecg: appendNew(fields.ecg, parsed.ecg_findings ? [parsed.ecg_findings] : []),
    imaging: fill(fields.imaging, parsed.imaging_findings),
    note: remaining && !fields.note.includes(remaining)
      ? (fields.note.trim() ? `${fields.note}\n\n${remaining}` : remaining) : fields.note,
  };
}

/** The boxes a card shows: those that fit its kind, plus any that hold text. */
function shownKeys(draft: Draft): Set<FieldKey> {
  const base = draft.kind === "manual" ? BY_TYPE[draft.type] : BY_DOCUMENT[draft.kind];
  const keys = new Set<FieldKey>(base);
  if (draft.kind !== "manual") {
    for (const key of Object.keys(draft.fields) as FieldKey[]) if (draft.fields[key].trim()) keys.add(key);
  }
  return keys;
}

/** The note's text for a card: only the boxes it shows, each under its heading. */
function compose(draft: Draft): string {
  const f = draft.fields;
  const keys = shownKeys(draft);
  const has = (key: FieldKey) => keys.has(key) && f[key].trim() !== "";
  if (draft.type === "other" && draft.kind === "manual") return f.note.trim();
  const list = (title: string, value: string) => `${title}:\n${toLines(value).map((l) => `- ${l}`).join("\n")}`;
  const sections: string[] = [];
  if (has("reason")) sections.push(`Reason for visit: ${f.reason.trim()}`);
  if (has("hpi")) sections.push(`History of presenting illness: ${f.hpi.trim()}`);
  if (has("pmh")) sections.push(list("Past medical history", f.pmh));
  if (has("meds")) sections.push(list("Home medications", f.meds));
  if (has("allergies")) sections.push(`Allergies: ${f.allergies.trim()}`);
  if (has("social")) sections.push(`Social history: ${f.social.trim()}`);
  if (has("family")) sections.push(`Family history: ${f.family.trim()}`);
  const vitals = [
    has("bp") ? `Blood pressure ${f.bp.trim()}` : "", has("hr") ? `Heart rate ${f.hr.trim()}` : "",
    has("rr") ? `Respiratory rate ${f.rr.trim()}` : "", has("temp") ? `Temperature ${f.temp.trim()}` : "",
    has("spo2") ? `SpO2 ${f.spo2.trim()}` : "",
  ].filter(Boolean);
  if (vitals.length) sections.push(`Vital signs: ${vitals.join(", ")}.`);
  if (has("exam")) sections.push(`Physical examination: ${f.exam.trim()}`);
  if (has("labs")) sections.push(list("Laboratory results", f.labs));
  if (has("ecg")) sections.push(`ECG findings: ${f.ecg.trim()}`);
  if (has("imaging")) sections.push(`Imaging findings: ${f.imaging.trim()}`);
  if (has("note")) sections.push(`Other findings:\n${f.note.trim()}`);
  return sections.join("\n\n");
}

const inputClass =
  "w-full rounded-[4px] border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20";
const fieldLabel = "mb-1 block text-sm font-medium text-stone-700";

/** The boxes for one card. */
function FieldBoxes({
  draft, onChange, onPaste,
}: {
  draft: Draft;
  onChange: (key: FieldKey, value: string) => void;
  onPaste?: (event: ClipboardEvent<HTMLTextAreaElement>) => void;
}) {
  const { t } = useI18n();
  const shown = shownKeys(draft);
  const f = draft.fields;
  const text = (key: FieldKey, label: string, rows: number) => shown.has(key) && (
    <label className="block">
      <span className={fieldLabel}>{label}</span>
      <textarea value={f[key]} onChange={(e) => onChange(key, e.target.value)} rows={rows} className={inputClass} />
    </label>
  );
  const line = (key: FieldKey, label: string) => shown.has(key) && (
    <label key={key} className="block">
      <span className={fieldLabel}>{label}</span>
      <input type="text" value={f[key]} onChange={(e) => onChange(key, e.target.value)} className={inputClass} />
    </label>
  );
  const vitalLabels: [FieldKey, string][] = [
    ["bp", t("bpLabel")], ["hr", t("hrLabel")], ["rr", t("rrLabel")], ["temp", t("tempLabel")], ["spo2", t("spo2Label")],
  ];
  const pair = (a: React.ReactNode, b: React.ReactNode) => (a || b) ? (
    <div className={`grid gap-4 ${a && b ? "sm:grid-cols-2" : ""}`}>{a}{b}</div>
  ) : null;
  const triple = [line("allergies", t("allergiesLabel")), line("social", t("socialLabel")), line("family", t("familyLabel"))];
  const noteLabel = draft.type === "other" && draft.kind === "manual" ? t("otherNoteLabel") : t("intakeNoteLabel");
  return (
    <div className="space-y-4">
      {VITAL_KEYS.some((key) => shown.has(key)) && (
        <fieldset>
          <legend className={fieldLabel}>{t("vitalsLabel")}</legend>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            {vitalLabels.filter(([key]) => shown.has(key)).map(([key, label]) => (
              <input key={key} type="text" value={f[key]} onChange={(e) => onChange(key, e.target.value)}
                placeholder={label} title={label} className={inputClass} />
            ))}
          </div>
        </fieldset>
      )}
      {line("reason", t("reasonLabel"))}
      {text("hpi", t("hpiLabel"), 3)}
      {pair(text("pmh", t("pmhLabel"), 4), text("meds", t("medsLabel"), 4))}
      {triple.some(Boolean) && (
        <div className={`grid gap-4 ${triple.filter(Boolean).length > 1 ? "sm:grid-cols-3" : ""}`}>{triple}</div>
      )}
      {text("exam", t("examLabel"), 3)}
      {pair(text("labs", t("labsLabel"), 3), text("ecg", t("ecgLabel"), 3))}
      {text("imaging", t("imagingLabel"), 3)}
      {shown.has("note") && (
        <label className="block">
          <span className={fieldLabel}>{noteLabel}</span>
          <textarea
            value={f.note}
            onChange={(e) => onChange("note", e.target.value)}
            onPaste={onPaste}
            rows={draft.type === "other" && draft.kind === "manual" ? 8 : 3}
            placeholder={draft.type === "other" && draft.kind === "manual" ? t("otherNotePlaceholder") : t("intakeNotePlaceholder")}
            className={inputClass}
          />
        </label>
      )}
    </div>
  );
}

export function AddEntrySection({
  caseId,
  onAdd,
  onEvidenceSaved,
  busy,
  intakeContent = "",
  slim = false,
  review,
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
  /** The intake entry's content; its sections pre-fill the manual card. */
  intakeContent?: string;
  /** Clinician review tools (review actions, reviewed lab/ECG), shown folded below the form in the dialog. */
  review?: ReactNode;
}) {
  const { locale, t } = useI18n();
  const prefill = useMemo(() => parseIntakeSections(intakeContent), [intakeContent]);
  const baseline = useCallback((): Draft => ({
    id: "manual", kind: "manual", type: "visit", title: "", time: null, evidence: [], measures: [], added: false,
    fields: { ...EMPTY_FIELDS, ...prefill },
  }), [prefill]);
  const [open, setOpen] = useState(false);
  const [manual, setManual] = useState<Draft>(baseline);
  const [docs, setDocs] = useState<Draft[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [dictating, setDictating] = useState(false);
  const [photographing, setPhotographing] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [readings, setReadings] = useState<Reading[]>([]);
  const [saveError, setSaveError] = useState<string | null>(null);
  const parseRequest = useRef<AbortController | null>(null);
  const readingNow = readings.some((reading) => reading.status === "reading");
  const drafts = docs.length > 0 ? docs : [manual];
  const hasDocs = docs.length > 0;

  const patchDraft = useCallback((id: string, change: (draft: Draft) => Draft) => {
    if (id === "manual") setManual(change);
    else setDocs((current) => current.map((draft) => draft.id === id ? change(draft) : draft));
  }, []);
  const setField = (id: string, key: FieldKey, value: string) =>
    patchDraft(id, (draft) => ({ ...draft, fields: { ...draft.fields, [key]: value } }));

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

  /** One document read by the backend becomes a card: its boxes filled, its lab and ECG values listed for the models. */
  const draftFromDocument = useCallback((doc: DocumentDraft): Draft => {
    const evidence: EvidenceItem[] = [
      ...doc.labs.map((lab): EvidenceItem => {
        const saveable = lab.collected_at !== null && lab.resulted_at !== null;
        return {
          id: lab.result_id, include: saveable && !lab.already_recorded, disabled: !saveable || lab.already_recorded,
          label: lab.test_name, detail: `${lab.value} ${lab.unit}`, at: lab.collected_at,
          note: lab.already_recorded ? t("docAlreadyRecorded") : saveable ? null : t("docNoTime"),
          payload: saveable ? { kind: "lab", result_id: lab.result_id, test_name: lab.test_name, value: lab.value,
            collected_at: lab.collected_at!, resulted_at: lab.resulted_at! } : null,
        };
      }),
      ...doc.ecgs.map((ecg, index): EvidenceItem => {
        const saveable = ecg.performed_at !== null;
        return {
          id: `ecg-${ecg.performed_at ?? index}`, include: saveable && !ecg.already_recorded, disabled: !saveable || ecg.already_recorded,
          label: "ECG", detail: Object.values(ecg.findings).join(", "), at: ecg.performed_at,
          note: ecg.already_recorded ? t("docAlreadyRecorded") : saveable ? null : t("docNoTime"),
          payload: saveable ? { kind: "ecg", performed_at: ecg.performed_at!, findings: ecg.findings } : null,
        };
      }),
    ];
    let fields: Fields = doc.entry ? mergeParsed(EMPTY_FIELDS, doc.entry) : { ...EMPTY_FIELDS, note: doc.source_text };
    // A document fills only the boxes that belong to it (an ECG's heart rate is not a second set of vitals).
    if (doc.document_type !== "other") {
      const allowed = new Set<FieldKey>(BY_DOCUMENT[doc.document_type]);
      fields = Object.fromEntries((Object.keys(fields) as FieldKey[]).map((key) => [key, allowed.has(key) ? fields[key] : ""])) as Fields;
    }
    const lifted = liftMeasures(fields.note);
    fields = { ...fields, note: lifted.note };
    return {
      id: `doc-${doc.title}-${doc.document_time ?? ""}-${Math.random().toString(36).slice(2, 7)}`,
      kind: doc.document_type, type: ENTRY_TYPE[doc.document_type], title: doc.title, time: doc.document_time,
      fields, evidence, measures: lifted.measures, added: false,
    };
  }, [t]);

  /** Read each chosen file in turn; a combined record yields one card per document inside it. */
  async function readFiles(files: FileList | File[]) {
    const queue = Array.from(files);
    if (!queue.length || busy || submitting) return;
    for (const file of queue) {
      const id = Date.now() + Math.random();
      setReadings((current) => [...current, { id, name: file.name, status: "reading", message: "" }]);
      try {
        const read = await parseDocuments(caseId, file);
        const fresh = read.map(draftFromDocument);
        setDocs((current) => {
          const novel = fresh.filter((draft) => !current.some((known) =>
            known.title === draft.title && known.time === draft.time));
          return [...current, ...novel].sort((a, b) => (a.time ?? "").localeCompare(b.time ?? ""));
        });
        setReadings((current) => current.map((item) => item.id === id
          ? { ...item, status: "done", message: read.map((doc) => doc.title).join(" · ") } : item));
      } catch (error) {
        setReadings((current) => current.map((item) => item.id === id
          ? { ...item, status: "error", message: error instanceof Error ? error.message : t("docFailed") } : item));
      }
    }
  }

  /** Dictation, photo or pasted text: parsed and merged into the first card. */
  const applyParsed = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || busy || submitting || parseRequest.current) return;
      const target = drafts[0].id;
      const controller = new AbortController();
      parseRequest.current = controller;
      setExtracting(true);
      setExtractError(null);
      try {
        const parsed = await parseEntryNote(trimmed, controller.signal);
        if (controller.signal.aborted) return;
        patchDraft(target, (draft) => ({
          ...draft,
          fields: mergeParsed(draft.fields, parsed),
          title: draft.title.trim() ? draft.title : parsed.reason ?? "",
        }));
      } catch {
        if (controller.signal.aborted) return;
        setExtractError(t("extractFailed"));
        patchDraft(target, (draft) => ({
          ...draft,
          fields: { ...draft.fields, note: draft.fields.note.trim() ? `${draft.fields.note}\n\n${trimmed}` : trimmed },
        }));
      } finally {
        if (parseRequest.current === controller) {
          parseRequest.current = null;
          if (!controller.signal.aborted) setExtracting(false);
        }
      }
    },
    [busy, submitting, drafts, patchDraft, t],
  );

  /** Paste: parse instead of letting the raw text land (it would duplicate
   * what the fields hold after parsing); the leftover stays in the box. */
  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const pasted = event.clipboardData.getData("text");
    if (drafts[0].type === "other" || !pasted.trim() || busy || submitting || extracting || dictating) return; // normal paste
    event.preventDefault();
    void applyParsed(pasted);
  }

  /** What a card is called when its title was left empty. */
  const autoTitle = (draft: Draft) => draft.title.trim() || draft.fields.reason.trim()
    || (entryTypeTerms[locale][draft.type] ?? draft.type);

  function reset() {
    setManual(baseline());
    setDocs([]);
    setReadings([]);
    setExtractError(null);
    setSaveError(null);
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy || submitting || extracting || dictating || readingNow) return;
    const ordered = [...drafts].sort((a, b) => (a.time ?? "").localeCompare(b.time ?? ""));
    const work = ordered.filter((draft) => (!draft.added && compose(draft)) ||
      draft.evidence.some((item) => item.include && !item.disabled && item.payload));
    if (work.length === 0) return;
    setSubmitting(true);
    setSaveError(null);
    const failures: string[] = [];
    let savedEvidence = false;
    try {
      for (const draft of work) {
        const title = autoTitle(draft);
        const content = compose(draft);
        if (!draft.added && content) {
          const f = draft.fields;
          const keys = shownKeys(draft);
          const triage = VITAL_KEYS.some((key) => keys.has(key)) || draft.measures.length > 0
            ? vitalsAssessment(draft.time, f.bp, f.hr, f.rr, f.temp, f.spo2, draft.measures) : null;
          const added = await onAdd({
            type: draft.type, title, content, ...(draft.time ? { occurred_at: draft.time } : {}),
            ...(triage ? { triage } : {}),
          });
          if (!added) { failures.push(title); break; } // the page shows why; later cards wait for the retry
          patchDraft(draft.id, (current) => ({ ...current, added: true }));
        }
        const chosen = draft.evidence.filter((item) => item.include && !item.disabled && item.payload)
          .sort((a, b) => (a.at ?? "").localeCompare(b.at ?? ""));
        for (const item of chosen) {
          try {
            await saveReviewedEvidence(caseId, item.payload!);
            savedEvidence = true;
            patchDraft(draft.id, (current) => ({ ...current, evidence: current.evidence.map((known) =>
              known.id === item.id ? { ...known, include: false, disabled: true, note: t("docAlreadyRecorded") } : known) }));
          } catch (error) {
            failures.push(`${item.label} ${item.detail}${error instanceof Error && error.message ? `: ${error.message}` : ""}`);
          }
        }
      }
    } finally {
      setSubmitting(false);
      if (savedEvidence) onEvidenceSaved?.();
    }
    if (failures.length) {
      setSaveError(`${t("docEvidenceFailedText")}: ${failures.join("; ")}`);
      return; // keep the dialog open so what failed can be retried
    }
    reset();
    setOpen(false);
  }

  const blocked = busy || submitting || extracting || dictating || readingNow;
  // A model is filling the boxes (pasted note, dictation or photo): they show as skeletons until it answers.
  const fillingFields = extracting || dictating || photographing;
  const dialog = (
    <>
      {/* Backdrop: click to close */}
      <div className="fixed inset-0 z-40 bg-stone-900/40" onClick={closeDialog} aria-hidden="true" />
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
            <CaptureOptions
              initial="attach"
              panels={{
                attach: (
                  <div
                    onDragOver={(event) => event.preventDefault()}
                    onDrop={(event) => { event.preventDefault(); void readFiles(event.dataTransfer.files); }}
                    className="rounded-md border-2 border-dashed border-stone-300 bg-stone-50 p-4"
                  >
                    <label className="block cursor-pointer">
                      <span className="block text-xs text-stone-600">{t("docUploadHint")}</span>
                      <input
                        type="file"
                        multiple
                        accept="application/pdf,image/jpeg,image/png,image/webp"
                        disabled={busy || submitting}
                        className="mt-2 block w-full text-sm text-stone-700 file:mr-3 file:rounded file:border file:border-stone-300 file:bg-white file:px-3 file:py-1.5 disabled:opacity-50"
                        onChange={(event) => {
                          const files = event.target.files ? Array.from(event.target.files) : [];
                          event.target.value = "";
                          void readFiles(files);
                        }}
                      />
                    </label>
                  </div>
                ),
                photo: <PhotoBlock onTranscribed={(text) => void applyParsed(text)} onProcessingChange={setPhotographing} disabled={blocked} />,
                dictate: (
                  <DictationBlock onTranscribed={applyParsed} onProcessingChange={setDictating}
                    disabled={busy || submitting || extracting} />
                ),
              }}
            />
            {readings.length > 0 && (
              <ul className="space-y-1 text-xs" aria-live="polite">
                {readings.map((reading) => (
                  <li key={reading.id} className={reading.status === "error" ? "text-red-700" : "text-stone-700"}>
                    <span className="font-medium">{reading.name}</span>{" "}
                    {reading.status === "reading" ? t("docReading") : `· ${reading.message || t("docFailed")}`}
                  </li>
                ))}
              </ul>
            )}
            {extracting && <p role="status" className="text-xs text-stone-700">{t("extractBusy")}</p>}
            {extractError && <p role="status" className="text-xs text-red-600">{extractError}</p>}

            {drafts.map((draft) => {
              const chosenCount = draft.evidence.filter((item) => item.include && !item.disabled).length;
              return (
                <div key={draft.id} className={hasDocs ? "space-y-4 rounded-lg border border-stone-200 p-4" : "space-y-4"}>
                  <div className="grid gap-4 sm:grid-cols-2">
                    {!hasDocs && (
                      <label className="block">
                        <span className={fieldLabel}>{t("typeLabel")}</span>
                        <select
                          value={draft.type}
                          onChange={(e) => patchDraft(draft.id, (current) => ({ ...current, type: e.target.value as AddEntryType }))}
                          className={inputClass}
                        >
                          {TYPE_OPTIONS.map((option) => (
                            <option key={option} value={option}>{entryTypeTerms[locale][option] ?? option}</option>
                          ))}
                        </select>
                      </label>
                    )}
                    <label className={`block ${hasDocs ? "sm:col-span-2" : ""}`}>
                      <span className={fieldLabel}>
                        {t("titleLabel")}
                        {hasDocs && (
                          <span className="ml-2 font-normal text-stone-500">
                            {entryTypeTerms[locale][draft.type] ?? draft.type}
                            {draft.time ? ` · ${formatTimestamp(draft.time, locale)}` : ""}
                            {draft.added ? ` · ${t("docAlreadyRecorded")}` : ""}
                          </span>
                        )}
                      </span>
                      <input
                        type="text"
                        value={draft.title}
                        onChange={(e) => patchDraft(draft.id, (current) => ({ ...current, title: e.target.value }))}
                        placeholder={autoTitle(draft) || t("titlePlaceholder")}
                        className={inputClass}
                      />
                    </label>
                  </div>
                  <div aria-busy={fillingFields || undefined} className={fillingFields ? FILLING_FIELDS : ""}>
                  <FieldBoxes
                    draft={draft}
                    onChange={(key, value) => setField(draft.id, key, value)}
                    onPaste={draft.id === drafts[0].id ? handlePaste : undefined}
                  />
                  </div>
                  {draft.evidence.length > 0 && (
                    <fieldset className="rounded-lg border border-stone-200 bg-stone-50 p-3">
                      <legend className="px-1 text-sm font-semibold text-stone-900">{t("docEvidenceTitle")}</legend>
                      <p className="mb-2 text-xs text-stone-600">{t("docEvidenceHint")}</p>
                      <ul className="space-y-1">
                        {draft.evidence.map((item) => (
                          <li key={item.id}>
                            <label className={`flex items-baseline gap-2 text-sm ${item.disabled ? "text-stone-500" : "text-stone-900"}`}>
                              <input
                                type="checkbox"
                                checked={item.include}
                                disabled={item.disabled || submitting}
                                onChange={(event) => patchDraft(draft.id, (current) => ({ ...current,
                                  evidence: current.evidence.map((known) => known.id === item.id
                                    ? { ...known, include: event.target.checked } : known) }))}
                              />
                              <span className="font-medium">{item.label}</span>
                              <span className="tabular-nums">{item.detail}</span>
                              {item.at && <span className="text-xs text-stone-500">{formatTimestamp(item.at, locale)}</span>}
                              {item.note && <span className="text-xs italic text-stone-500">{item.note}</span>}
                            </label>
                          </li>
                        ))}
                      </ul>
                      <span className="sr-only">{chosenCount}</span>
                    </fieldset>
                  )}
                  {hasDocs && !draft.added && (
                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => setDocs((current) => current.filter((known) => known.id !== draft.id))}
                      className="text-xs text-stone-500 underline hover:text-stone-900 disabled:opacity-50"
                    >
                      {t("docRemove")}
                    </button>
                  )}
                </div>
              );
            })}
            {/* A document still being read: its card's place, as a skeleton, until the model has parsed it. */}
            {readings.filter((reading) => reading.status === "reading").map((reading) => (
              <SkeletonCard key={`reading-${reading.id}`} lines={6} />
            ))}
            {saveError && <p role="alert" className="text-xs text-red-700">{saveError}</p>}

            <div className="flex gap-3">
              <button
                type="submit"
                disabled={blocked}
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
                onClick={reset}
                disabled={blocked}
                className="rounded-[4px] px-4 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {t("resetForm")}
              </button>
            </div>
          </form>
          {review && (
            <details className="mt-5 rounded-lg border border-stone-200 px-3 py-2">
              <summary className="cursor-pointer text-sm font-semibold text-stone-900">{t("reviewWorkflow")}</summary>
              <div className="mt-2">{review}</div>
            </details>
          )}
        </section>
      </div>
    </>
  );

  if (slim) {
    // The slim trigger stays mounted while the dialog is open — the action
    // keeps its place in the summary bar instead of vanishing behind the modal.
    return (
      <>
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="shrink-0 rounded-[4px] border border-stone-900 px-3.5 py-1.5 text-sm font-semibold text-stone-900 transition hover:bg-stone-100"
        >
          {t("addInfoButton")}
        </button>
        {open && dialog}
      </>
    );
  }
  if (!open) {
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
  return dialog;
}
