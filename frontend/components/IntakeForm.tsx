"use client";

/**
 * Empty-state intake card: shown when no patient case exists yet.
 * Structured fields through family history (reason, history, comorbidities,
 * medications, allergies, social, family) plus a free-text box for the rest
 * (vitals, labs, ECG…). Pasting an admission note auto-fills the
 * empty fields via POST /intake-parse; whatever doesn't fit stays in the
 * free-text box. The reviewed assessment is saved with the assembled note.
 */

import { useEffect, useState, useSyncExternalStore, type ClipboardEvent, type FormEvent } from "react";
import type { CreateCaseRequest, IntakeParseResult, Sex, TriageAssessmentInput, TriageDraft, TriageFinding, TriageVital } from "@/lib/types";
import { mapTriageSheet, parseIntakeNote, parseTriageSheet } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { CaptureOptions } from "./CaptureOptions";
import { DictationBlock } from "./DictationBlock";
import { FILLING_FIELDS, SkeletonText } from "./Skeleton";

const VITALS = [
  { key: "systolic_bp", label: "triageSystolic", noteLabel: "Systolic BP", unit: "mmHg", sql: "vitals.value (sbp)" },
  { key: "diastolic_bp", label: "triageDiastolic", noteLabel: "Diastolic BP", unit: "mmHg", sql: "vitals.value (dbp)" },
  { key: "heart_rate", label: "hrLabel", noteLabel: "Pulse", unit: "bpm", sql: "vitals.value (hr)" },
  { key: "respiratory_rate", label: "rrLabel", noteLabel: "Respiratory rate", unit: "/min", sql: "vitals.value (respiratory_rate)" },
  { key: "temperature_c", label: "tempLabel", noteLabel: "Temperature", unit: "°C", sql: "vitals.value (temperature)" },
  { key: "oxygen_saturation", label: "spo2Label", noteLabel: "SpO₂", unit: "%", sql: "triage_assessments.oxygen_saturation" },
] as const;

const ARRIVALS = [
  ["Walk-in", "arrivalWalkIn"], ["Ambulance", "arrivalAmbulance"], ["Transfer", "arrivalTransfer"],
] as const;
const STRUCTURED_LABEL = /^(ctas( level)?|arrival( mode)?|pain( score)?|weight|height|bmi)$/i;

function currentLocalTime() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

/** The database column behind a field: a developer aid, shown only with ?schema in the address. */
function SqlField({ name }: { name: string }) {
  // The URL is browser-only external state: the server renders false and the
  // client snapshot takes over after hydration (the app's established pattern).
  const shown = useSyncExternalStore(
    () => () => {},
    () => new URLSearchParams(window.location.search).has("schema"),
    () => false,
  );
  if (!shown) return null;
  return <code className="mt-0.5 block break-words text-[10px] leading-snug text-stone-500">{name}</code>;
}

/** Split a textarea's lines into trimmed, non-empty items. */
function toLines(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

export function IntakeForm({
  onSubmit,
  onAttach,
  busy,
}: {
  onSubmit: (request: CreateCaseRequest) => void;
  onAttach: (caseId: string, note: string, assessment: TriageAssessmentInput) => void;
  busy: boolean;
}) {
  const { t } = useI18n();
  const [name, setName] = useState("");
  const [age, setAge] = useState("");
  const [sex, setSex] = useState<"" | "male" | "female">("");
  const [reason, setReason] = useState("");
  const [hpi, setHpi] = useState("");
  const [pmh, setPmh] = useState("");
  const [meds, setMeds] = useState("");
  const [allergies, setAllergies] = useState("");
  const [social, setSocial] = useState("");
  const [family, setFamily] = useState("");
  const [note, setNote] = useState("");
  const [weight, setWeight] = useState("");
  const [height, setHeight] = useState("");
  const [pain, setPain] = useState("");
  const [ctas, setCtas] = useState("");
  const [arrival, setArrival] = useState("");
  const [investigationsOpen, setInvestigationsOpen] = useState(false);
  const [vitals, setVitals] = useState<Partial<Record<TriageVital, string>>>({});
  const [assessedAt, setAssessedAt] = useState(currentLocalTime);
  const [assessedAtEdited, setAssessedAtEdited] = useState(false);
  const [additionalFindings, setAdditionalFindings] = useState<TriageFinding[]>([]);
  const [extracting, setExtracting] = useState(false);
  const [dictating, setDictating] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);
  const [triage, setTriage] = useState<(TriageDraft & { url: string }) | null>(null);
  const [readingSheet, setReadingSheet] = useState(false);
  const [sheetError, setSheetError] = useState<string | null>(null);
  const [selectedChart, setSelectedChart] = useState("");
  const locked = busy || extracting || readingSheet;
  // A model is filling the fields (typed note, sheet or dictation): they show as skeletons until it answers.
  const filling = extracting || readingSheet || dictating;
  const sourceUrl = triage?.url;

  useEffect(() => () => {
    if (sourceUrl) URL.revokeObjectURL(sourceUrl);
  }, [sourceUrl]);

  function fillDraft(parsed: IntakeParseResult) {
    const list = (values: string[]) => values.join("\n");
    setName((current) => current.trim() ? current : (parsed.name ?? ""));
    setAge((current) => {
      const years = parsed.age;
      return !current.trim() && years !== null && years >= 0 && years <= 130 ? String(years) : current;
    });
    setSex((current) => current || parsed.sex || "");
    setReason((current) => current.trim() ? current : (parsed.reason ?? ""));
    setHpi((current) => current.trim() ? current : (parsed.presenting_illness ?? ""));
    setPmh((current) => current.trim() ? current : list(parsed.medical_history));
    setMeds((current) => current.trim() ? current : list(parsed.medications));
    setAllergies((current) => current.trim() ? current : (parsed.allergies ?? ""));
    setSocial((current) => current.trim() ? current : (parsed.social_history ?? ""));
    setFamily((current) => current.trim() ? current : (parsed.family_history ?? ""));
    // Body measurements the model left in the free text move to their fields (and out of the notes).
    let remainingText = parsed.remaining_text;
    const measure = (name: RegExp, apply: (value: string) => void) => {
      const match = remainingText.match(name);
      if (!match) return;
      apply(match[1]);
      remainingText = remainingText.replace(match[0], "");
    };
    measure(/^[ \t]*Weight[ \t:]+(\d+(?:\.\d+)?)[ \t]*kg[ \t]*$/im, (value) => setWeight((current) => current || value));
    measure(/^[ \t]*Height[ \t:]+(\d+(?:\.\d+)?)[ \t]*cm[ \t]*$/im, (value) => setHeight((current) => current || value));
    remainingText = remainingText.replace(/^[ \t]*BMI[ \t:]+[\d.]+[ \t]*kg\/m²[ \t]*$/im, "");
    const remaining = remainingText.replace(/\n{3,}/g, "\n\n").trim();
    if (remaining) {
      setNote((current) => current.trim() ? `${current}\n\n${remaining}` : remaining);
      setInvestigationsOpen(true);
    }
  }

  function applyTriageFields(draft: TriageDraft) {
    const parsed = draft.intake;
    if (!parsed) return;
    fillDraft(parsed);
    setVitals((current) => ({
      ...Object.fromEntries(VITALS.flatMap(({ key }) => {
        const value = parsed[key];
        return value == null ? [] : [[key, String(value)]];
      })),
      ...current,
    }));
    const detectedTime = parsed.assessed_at_local;
    if (!assessedAtEdited && detectedTime && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(detectedTime) &&
      !Number.isNaN(new Date(detectedTime).getTime())) {
      setAssessedAt(detectedTime);
    }
    const extra: TriageFinding[] = [];
    for (const finding of parsed.additional_findings ?? []) {
      const label = finding.label.trim().toLowerCase();
      const number = finding.value.match(/\d+(\.\d+)?/)?.[0] ?? "";
      if (!STRUCTURED_LABEL.test(label)) extra.push(finding);
      else if (label.startsWith("ctas")) setCtas((current) => current || (/^[1-5]$/.test(number[0] ?? "") ? number[0] : ""));
      else if (label.startsWith("weight")) setWeight((current) => current || number);
      else if (label.startsWith("height")) setHeight((current) => current || number);
      else if (label.startsWith("pain")) setPain((current) => current || number);
      else if (label.startsWith("arrival")) {
        const match = ARRIVALS.find(([value]) => finding.value.toLowerCase().includes(value.toLowerCase().replace("-", "")) ||
          finding.value.toLowerCase().includes(value.toLowerCase()));
        if (match) setArrival((current) => current || match[0]);
      }
    }
    setAdditionalFindings(extra);
  }

  async function retryTriageMapping() {
    if (!triage || triage.intake || locked) return;
    setSheetError(null);
    setReadingSheet(true);
    try {
      const draft = await mapTriageSheet(triage.source_text);
      applyTriageFields(draft);
      setTriage({ ...draft, url: triage.url });
    } catch (err) {
      setSheetError(err instanceof Error ? err.message : t("triageUploadError"));
    } finally {
      setReadingSheet(false);
    }
  }

  async function uploadSheet(file: File) {
    if (locked || triage) return;
    setSheetError(null);
    setReadingSheet(true);
    try {
      const draft = await parseTriageSheet(file);
      applyTriageFields(draft);
      const allowedTypes = ["application/pdf", "image/jpeg", "image/png", "image/webp"];
      const type = allowedTypes.includes(file.type) ? file.type : "application/octet-stream";
      setTriage({ ...draft, url: URL.createObjectURL(file.slice(0, file.size, type)) });
    } catch (err) {
      setSheetError(err instanceof Error ? err.message : t("triageUploadError"));
    } finally {
      setReadingSheet(false);
    }
  }

  /**
   * Parse pasted/dictated note text: fill every EMPTY structured field and
   * keep the leftover (vitals, labs, ECG…) in the free-text box. Manual
   * entries are never overwritten; on failure the raw text lands in the box
   * so nothing is ever lost.
   */
  async function applyParsed(text: string) {
    const trimmed = text.trim();
    if (!trimmed || locked) return;
    setExtracting(true);
    setExtractError(null);
    try {
      fillDraft(await parseIntakeNote(trimmed));
    } catch {
      setExtractError(t("extractFailed"));
      setNote((prev) => (prev.trim() ? `${prev}\n\n${trimmed}` : trimmed));
    } finally {
      setExtracting(false);
    }
  }

  /** Paste the note: never let the raw text land — it would duplicate what the
   * fields hold after parsing. Parse instead, keep the leftover in the box. */
  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const pasted = event.clipboardData.getData("text");
    if (!pasted.trim() || locked) return;
    event.preventDefault();
    void applyParsed(pasted);
  }

  /** Clear every field (manual or auto-filled alike). */
  function handleReset() {
    setName("");
    setAge("");
    setSex("");
    setReason("");
    setHpi("");
    setPmh("");
    setMeds("");
    setAllergies("");
    setSocial("");
    setFamily("");
    setNote("");
    setWeight("");
    setHeight("");
    setPain("");
    setCtas("");
    setArrival("");
    setInvestigationsOpen(false);
    setVitals({});
    setAssessedAt(currentLocalTime());
    setAssessedAtEdited(false);
    setAdditionalFindings([]);
    setExtractError(null);
    setTriage(null);
    setSheetError(null);
    setSelectedChart("");
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const sections: string[] = [];
    if (reason.trim()) sections.push(`Reason for admission: ${reason.trim()}`);
    if (hpi.trim()) sections.push(`History of presenting illness: ${hpi.trim()}`);
    const vitalLines = VITALS.flatMap(({ key, noteLabel, unit }) => {
      const value = vitals[key]?.trim();
      return value ? [`${noteLabel}: ${value} ${unit}`] : [];
    });
    if (vitalLines.length) sections.push(`Vital signs:\n${vitalLines.join("\n")}`);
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
    if (note.trim()) sections.push(`Other findings:\n${note.trim()}`);
    if (allFindings.length) sections.push(`Additional triage findings:\n${allFindings.map(({ label, value }) => `${label}: ${value}`).join("\n")}`);
    const intakeNote = sections.join("\n\n");
    const time = new Date(assessedAt);
    if (!intakeNote || locked || Number.isNaN(time.getTime())) return;
    const assessment: TriageAssessmentInput = {
      assessed_at: time.toISOString(),
      complaint: reason.trim() || undefined,
      narrative: hpi.trim() || undefined,
      medical_history: pmhLines,
      medications: medLines,
      allergies: allergies.trim() || undefined,
      social_history: social.trim() || undefined,
      family_history: family.trim() || undefined,
      other_findings: note.trim() || undefined,
      additional_findings: allFindings,
      source_text: triage?.source_text,
      ...Object.fromEntries(VITALS.flatMap(({ key }) => {
        const value = vitals[key]?.trim();
        return value ? [[key, Number(value)]] : [];
      })),
    };
    if (selectedChart) {
      const match = triage?.matches.find((item) => item.case_id === selectedChart);
      if (match?.name && window.confirm(t("triageAttachConfirm")(match.name))) {
        onAttach(match.case_id, intakeNote, assessment);
      }
      return;
    }
    if (triage?.matches.length && !window.confirm(t("triageCreateConfirm"))) return;
    const request: CreateCaseRequest = {
      intake_note: intakeNote,
      triage: assessment,
      ...(name.trim() ? { name: name.trim() } : {}),
      ...(age.trim() ? { age: Number(age) } : {}),
      ...(sex ? { sex: sex as Sex } : {}),
    };
    onSubmit(request);
  }

  const bmi = Number(weight) > 0 && Number(height) > 0 ? (Number(weight) / (Number(height) / 100) ** 2).toFixed(1) : "";
  const structuredFindings: TriageFinding[] = [
    ctas && { label: "CTAS", value: ctas },
    arrival && { label: "Arrival mode", value: arrival },
    pain && { label: "Pain score", value: `${pain}/10` },
    weight && { label: "Weight", value: `${weight} kg` },
    height && { label: "Height", value: `${height} cm` },
    bmi && { label: "BMI", value: `${bmi} kg/m²` },
  ].filter(Boolean) as TriageFinding[];
  const findings = additionalFindings.map(({ label, value }) => ({ label: label.trim(), value: value.trim() }))
    .filter(({ label, value }) => label && value);
  const allFindings = [...structuredFindings, ...findings];
  const hasNote = allFindings.length > 0 || [reason, hpi, pmh, meds, allergies, social, family, note, ...Object.values(vitals)]
    .some((value) => value.trim());
  const hasContent = hasNote || Boolean(name.trim() || age.trim() || sex);

  const inputClass =
    "w-full rounded-md border border-stone-200 bg-stone-50/70 px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-stone-900/15";

  const fieldLabel = "mb-1 block text-sm font-medium text-stone-700";
  const sectionLabel = "text-xs font-semibold uppercase tracking-wider text-stone-600";

  return (
    <div className="mx-auto w-full max-w-5xl rounded-xl bg-white px-4 py-6 sm:px-7 sm:py-7">
      <div className="mb-6 border-b border-stone-200 pb-4">
        <p className={`${sectionLabel} mb-1`}>{t("intakeHeading")}</p>
        <h1 className="text-2xl font-semibold tracking-tight text-stone-900">{t("triageSheetHeading")}</h1>
      </div>
      <form onSubmit={handleSubmit} className={triage ? "grid gap-6 xl:grid-cols-[minmax(0,2.5fr)_minmax(0,1fr)]" : "space-y-5"}>
        <section className={`min-w-0 space-y-3 ${triage ? "rounded-lg bg-stone-50 p-4 xl:col-start-2 xl:row-start-1 xl:self-start" : ""}`}>
          {!triage && (
            <CaptureOptions
              initial="attach"
              panels={{
                attach: (
                  <label className="block">
                    <span className={fieldLabel}>{t("triageUpload")}</span>
                    <input
                      type="file"
                      accept="application/pdf,image/jpeg,image/png,image/webp"
                      disabled={locked || hasContent}
                      className="block w-full text-sm text-stone-700 file:mr-3 file:rounded file:border file:border-stone-300 file:bg-white file:px-3 file:py-1.5 disabled:opacity-50"
                      onChange={(event) => {
                        const file = event.target.files?.[0];
                        event.target.value = "";
                        if (file) void uploadSheet(file);
                      }}
                    />
                    <span className="mt-1 block text-xs text-stone-500">{t("triageUploadHint")}</span>
                  </label>
                ),
                // A photo of the triage sheet goes through the same reader as an attached file.
                photo: (
                  <div className="rounded-md border border-stone-200 bg-stone-50 p-4">
                    <label className={`inline-block cursor-pointer rounded-[4px] border border-stone-300 bg-white px-3 py-1.5 text-sm font-medium text-stone-700 transition hover:bg-stone-100 ${
                      locked || hasContent ? "pointer-events-none opacity-50" : ""}`}>
                      {t("attachPhoto")}
                      <input
                        type="file"
                        accept="image/*"
                        capture="environment"
                        className="sr-only"
                        disabled={locked || hasContent}
                        onChange={(event) => {
                          const file = event.target.files?.[0];
                          event.target.value = "";
                          if (file) void uploadSheet(file);
                        }}
                      />
                    </label>
                    <p className="mt-2 text-sm text-stone-500">{t("photoHint")}</p>
                  </div>
                ),
                dictate: (
                  <DictationBlock onTranscribed={applyParsed} onProcessingChange={setDictating}
                    disabled={busy || extracting || readingSheet} />
                ),
              }}
            />
          )}
          {readingSheet && (
            <div className="space-y-3">
              <p role="status" className="text-sm text-stone-600">{t("triageReading")}</p>
              <SkeletonText lines={5} />
            </div>
          )}
          {sheetError && <p role="alert" className="text-sm text-red-700">{sheetError}</p>}
          {triage && (
            <>
              <h2 className={sectionLabel}>{t("triageDetected")}</h2>
              <p role="status" className="text-sm text-stone-700">{t(triage.intake ? "triageReview" : "triageMappingFailed")}</p>
              {!triage.intake && (
                <button type="button" disabled={locked} onClick={retryTriageMapping}
                  className="block rounded-md border border-stone-300 bg-white px-3 py-1.5 text-sm font-medium disabled:opacity-50">
                  {t("triageRetryMapping")}
                </button>
              )}
              <a href={triage.url} target="_blank" rel="noopener noreferrer" className="text-sm font-medium underline">
                {t("triageSource")}
              </a>
              <details open={!triage.intake || undefined}>
                <summary className="cursor-pointer text-sm text-stone-700">{t("triageTranscription")}</summary>
                <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap rounded border border-stone-200 bg-white p-3 text-xs">{triage.source_text}</pre>
                <SqlField name="triage_assessments.source_text" />
              </details>
              {additionalFindings.length > 0 && (
                <fieldset disabled={locked} className="min-w-0">
                  <legend className="text-sm font-medium text-stone-700">{t("triageExtraFindings")}</legend>
                  <SqlField name="triage_assessments.additional_findings" />
                  <div className="mt-2 max-h-80 space-y-2 overflow-auto pr-1">
                    {additionalFindings.map((finding, index) => (
                      <label key={index} className="block">
                        <span className={fieldLabel}>{finding.label}</span>
                        <textarea
                          rows={2}
                          value={finding.value}
                          onChange={(event) => {
                            const value = event.target.value;
                            setAdditionalFindings((current) => current.map((item, i) => i === index ? { ...item, value } : item));
                          }}
                          className={inputClass}
                        />
                      </label>
                    ))}
                  </div>
                </fieldset>
              )}
              {triage.matches.length > 0 && (
                <label className="block">
                  <span className={fieldLabel}>{t("triageMatches")}</span>
                  <select value={selectedChart} onChange={(event) => setSelectedChart(event.target.value)} disabled={locked} className={inputClass}>
                    <option value="">{t("createProfile")}</option>
                    {triage.matches.map((match) => (
                      <option key={match.case_id} value={match.case_id}>
                        {[match.name, match.age === null ? null : t("ageYears")(match.age), match.sex ? t(match.sex) : null, match.case_id].filter(Boolean).join(" · ")}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </>
          )}
        </section>
        <fieldset disabled={locked} aria-busy={filling || undefined}
          className={`@container min-w-0 space-y-5 xl:col-start-1 xl:row-start-1 ${filling ? FILLING_FIELDS : ""}`}>
          <label className="block max-w-sm">
            <span className={fieldLabel}>{t("triageTime")}</span>
            <input
              type="datetime-local"
              required
              value={assessedAt}
              onChange={(event) => {
                setAssessedAtEdited(true);
                setAssessedAt(event.target.value);
              }}
              className={inputClass}
            />
            <SqlField name={selectedChart
              ? "triage_assessments.assessed_at"
              : "triage_assessments.assessed_at · patients.presentation_time"} />
          </label>
          <div className="grid grid-cols-2 gap-3 @md:grid-cols-[2fr_1fr_1fr]">
            <label className="col-span-2 block @md:col-span-1">
              <span className={fieldLabel}>{t("nameLabel")}</span>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t("optional")}
                className={inputClass}
              />
              {!selectedChart && <SqlField name="patients.name" />}
            </label>
            <label className="block">
              <span className={fieldLabel}>{t("ageLabel")}</span>
              <input
                type="number"
                min="0"
                max="130"
                value={age}
                onChange={(e) => setAge(e.target.value)}
                placeholder={t("optional")}
                className={inputClass}
              />
              {!selectedChart && <SqlField name="patients.age" />}
            </label>
            <label className="block">
              <span className={fieldLabel}>{t("sexLabel")}</span>
              <select
                value={sex}
                onChange={(e) => setSex(e.target.value as "" | "male" | "female")}
                className={inputClass}
              >
                <option value="">{t("optional")}</option>
                <option value="male">{t("male")}</option>
                <option value="female">{t("female")}</option>
              </select>
              {!selectedChart && <SqlField name="patients.sex" />}
            </label>
          </div>

          <div className="grid grid-cols-3 gap-3">
            <label className="block">
              <span className={fieldLabel}>{t("ctasLabel")}</span>
              <select value={ctas} onChange={(e) => setCtas(e.target.value)} className={inputClass}>
                <option value="">{t("optional")}</option>
                {[1, 2, 3, 4, 5].map((level) => <option key={level} value={String(level)}>{level}</option>)}
              </select>
            </label>
            <label className="block">
              <span className={fieldLabel}>{t("arrivalLabel")}</span>
              <select value={arrival} onChange={(e) => setArrival(e.target.value)} className={inputClass}>
                <option value="">{t("optional")}</option>
                {ARRIVALS.map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}
              </select>
            </label>
            <label className="block">
              <span className={fieldLabel}>{t("painLabel")} <span className="font-normal text-stone-500">(0–10)</span></span>
              <input type="number" inputMode="numeric" min="0" max="10" step="1" value={pain}
                onChange={(e) => setPain(e.target.value)} className={`${inputClass} tabular-nums`} />
            </label>
          </div>

          <label className="block">
            <span className={fieldLabel}>{t("triageComplaint")}</span>
            <input
              type="text"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              className={inputClass}
            />
            <SqlField name={selectedChart
              ? "triage_assessments.complaint"
              : "triage_assessments.complaint · patients.presenting_complaint · admission_reasons.admission_reason*"} />
          </label>

          <div className="grid gap-5 @lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
            <label className="flex min-w-0 flex-col">
              <span className={fieldLabel}>{t("triageNarrative")}</span>
              <textarea
                value={hpi}
                onChange={(e) => setHpi(e.target.value)}
                rows={5}
                className={`${inputClass} flex-1`}
              />
              <SqlField name={selectedChart
                ? "triage_assessments.narrative"
                : "triage_assessments.narrative · patients.presenting_complaint"} />
            </label>
            <fieldset className="min-w-0 rounded-lg bg-stone-50 px-3 pb-3">
              <legend className="px-1 text-sm font-medium text-stone-700">{t("vitalsLabel")}</legend>
              <div className="mt-1 grid grid-cols-2 gap-x-3 gap-y-2">
                {VITALS.map(({ key, label, unit, sql }) => (
                  <label key={key} className="min-w-0">
                    <span className="mb-1 block text-xs text-stone-600">{t(label)} <span className="text-stone-500">({unit})</span></span>
                    <input
                      type="number"
                      inputMode="decimal"
                      step="any"
                      min={key === "oxygen_saturation" ? 0 : 0.01}
                      max={key === "oxygen_saturation" ? 100 : undefined}
                      value={vitals[key] ?? ""}
                      onChange={(event) => setVitals({ ...vitals, [key]: event.target.value })}
                      className={`${inputClass} py-1.5 tabular-nums`}
                    />
                    <SqlField name={sql} />
                  </label>
                ))}
              </div>
              <SqlField name="vitals.measurement_time · vitals.vital_type · vitals.unit" />
              <div className="mt-3 grid grid-cols-3 gap-x-3 gap-y-2 border-t border-stone-200 pt-3">
                <label className="min-w-0">
                  <span className="mb-1 block text-xs text-stone-600">{t("weightLabel")} <span className="text-stone-500">(kg)</span></span>
                  <input type="number" inputMode="decimal" step="any" min="1" max="500" value={weight}
                    onChange={(event) => setWeight(event.target.value)} className={`${inputClass} py-1.5 tabular-nums`} />
                </label>
                <label className="min-w-0">
                  <span className="mb-1 block text-xs text-stone-600">{t("heightLabel")} <span className="text-stone-500">(cm)</span></span>
                  <input type="number" inputMode="decimal" step="any" min="30" max="250" value={height}
                    onChange={(event) => setHeight(event.target.value)} className={`${inputClass} py-1.5 tabular-nums`} />
                </label>
                <label className="min-w-0">
                  <span className="mb-1 block text-xs text-stone-600">{t("bmiLabel")} <span className="text-stone-500">(kg/m²)</span></span>
                  <input type="text" readOnly tabIndex={-1} value={bmi} placeholder="—"
                    className={`${inputClass} cursor-default bg-stone-100 py-1.5 tabular-nums`} />
                </label>
              </div>
            </fieldset>
          </div>

          <section className="border-t border-stone-200 pt-4">
            <h2 className={`${sectionLabel} mb-3`}>{t("triageHistoryHeading")}</h2>
            <div className="grid gap-3 @md:grid-cols-2">
              <label className="block">
                <span className={fieldLabel}>{t("pmhLabel")}</span>
                <textarea
                  value={pmh}
                  onChange={(e) => setPmh(e.target.value)}
                  rows={3}
                  className={inputClass}
                />
                <SqlField name={selectedChart
                  ? "triage_assessments.medical_history"
                  : "triage_assessments.medical_history · comorbidities.comorbidity*"} />
              </label>
              <label className="block">
                <span className={fieldLabel}>{t("medsLabel")}</span>
                <textarea
                  value={meds}
                  onChange={(e) => setMeds(e.target.value)}
                  rows={3}
                  className={inputClass}
                />
                <SqlField name="triage_assessments.medications" />
              </label>
            </div>

            <div className="mt-3 grid gap-3 @lg:grid-cols-3">
              <label className="block">
                <span className={fieldLabel}>{t("allergiesLabel")}</span>
                <input
                  type="text"
                  value={allergies}
                  onChange={(e) => setAllergies(e.target.value)}
                  className={inputClass}
                />
                <SqlField name="triage_assessments.allergies" />
              </label>
              <label className="block">
                <span className={fieldLabel}>{t("socialLabel")}</span>
                <input
                  type="text"
                  value={social}
                  onChange={(e) => setSocial(e.target.value)}
                  className={inputClass}
                />
                <SqlField name="triage_assessments.social_history" />
              </label>
              <label className="block">
                <span className={fieldLabel}>{t("familyLabel")}</span>
                <input
                  type="text"
                  value={family}
                  onChange={(e) => setFamily(e.target.value)}
                  className={inputClass}
                />
                <SqlField name="triage_assessments.family_history" />
              </label>
            </div>
            {!selectedChart && <p className="mt-2 text-xs text-stone-500">* {t("triageVocabulary")}</p>}
          </section>

          <details open={investigationsOpen} onToggle={(event) => setInvestigationsOpen(event.currentTarget.open)}
            className="rounded-lg border border-stone-200 px-3 py-2">
            <summary className="cursor-pointer text-sm font-medium text-stone-700">{t("investigationsTitle")}</summary>
            <p className="mt-2 text-xs text-stone-500">{t("investigationsHint")}</p>
            <label className="mt-2 block">
              <span className={fieldLabel}>{t("intakeNoteLabel")}</span>
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onPaste={handlePaste}
                rows={4}
                placeholder={t("intakeNotePlaceholder")}
                className={inputClass}
              />
              <SqlField name="triage_assessments.other_findings" />
              {extracting && (
                <span className="mt-1 flex items-center gap-1.5 text-xs text-stone-700">
                  <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-stone-900 border-t-transparent" />
                  {t("extractBusy")}
                </span>
              )}
              {extractError && <span className="mt-1 block text-xs text-red-600">{extractError}</span>}
            </label>
          </details>

          <div className="flex gap-3">
            <button
              type="submit"
              disabled={locked || dictating || !hasNote}
              className="flex-1 rounded-[4px] bg-stone-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-stone-700 disabled:cursor-not-allowed disabled:bg-stone-300"
            >
              {selectedChart
                ? t(busy ? "triageSaving" : "triageAttach")
                : t(busy ? "creatingProfile" : "createProfile")}
            </button>
            <button
              type="button"
              onClick={handleReset}
              disabled={locked}
              className="rounded-[4px] px-4 py-2.5 text-sm font-medium text-stone-600 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {t("resetForm")}
            </button>
          </div>
          <SqlField name="entries.content" />
        </fieldset>
      </form>
    </div>
  );
}
