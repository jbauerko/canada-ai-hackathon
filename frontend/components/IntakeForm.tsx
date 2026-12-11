"use client";

/**
 * Empty-state intake card: shown when no patient case exists yet.
 * Structured fields through family history (reason, history, comorbidities,
 * medications, allergies, social, family) plus a free-text box for the rest
 * (vitals, labs, ECG…). Pasting or dictating an admission note auto-fills the
 * empty fields via POST /intake-parse; whatever doesn't fit stays in the
 * free-text box. Everything feeds the assembled intake note — the risk-agent
 * extraction today, the Step-1 model later.
 */

import { useCallback, useState, type ClipboardEvent, type FormEvent } from "react";
import type { CreateCaseRequest, Sex } from "@/lib/types";
import { parseIntakeNote } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { DictationBlock } from "@/components/DictationBlock";

/** Split a textarea's lines into trimmed, non-empty items. */
function toLines(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

export function IntakeForm({
  onSubmit,
  busy,
}: {
  onSubmit: (request: CreateCaseRequest) => void;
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
  const [extracting, setExtracting] = useState(false);
  const [extractError, setExtractError] = useState<string | null>(null);

  /**
   * Parse pasted/dictated note text: fill every EMPTY structured field and
   * keep the leftover (vitals, labs, ECG…) in the free-text box. Manual
   * entries are never overwritten; on failure the raw text lands in the box
   * so nothing is ever lost.
   */
  const applyParsed = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || busy || extracting) return;
      setExtracting(true);
      setExtractError(null);
      try {
        const parsed = await parseIntakeNote(trimmed);
        if (parsed.name && !name.trim()) setName(parsed.name);
        if (parsed.age !== null && parsed.age > 0 && !age.trim()) {
          setAge(String(parsed.age));
        }
        if (parsed.sex && !sex) setSex(parsed.sex);
        if (parsed.reason && !reason.trim()) setReason(parsed.reason);
        if (parsed.presenting_illness && !hpi.trim()) setHpi(parsed.presenting_illness);
        if (parsed.medical_history.length > 0 && !pmh.trim()) {
          setPmh(parsed.medical_history.join("\n"));
        }
        if (parsed.medications.length > 0 && !meds.trim()) {
          setMeds(parsed.medications.join("\n"));
        }
        if (parsed.allergies && !allergies.trim()) setAllergies(parsed.allergies);
        if (parsed.social_history && !social.trim()) setSocial(parsed.social_history);
        if (parsed.family_history && !family.trim()) setFamily(parsed.family_history);
        const remaining = parsed.remaining_text.trim();
        if (remaining) {
          setNote((prev) => (prev.trim() ? `${prev}\n\n${remaining}` : remaining));
        }
      } catch {
        setExtractError(t("extractFailed"));
        setNote((prev) => (prev.trim() ? `${prev}\n\n${trimmed}` : trimmed));
      } finally {
        setExtracting(false);
      }
    },
    [
      busy,
      extracting,
      name,
      age,
      sex,
      reason,
      hpi,
      pmh,
      meds,
      allergies,
      social,
      family,
      t,
    ],
  );

  /** Paste the note: never let the raw text land — it would duplicate what the
   * fields hold after parsing. Parse instead, keep the leftover in the box. */
  function handlePaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const pasted = event.clipboardData.getData("text");
    if (!pasted.trim() || busy || extracting) return; // fall back to a normal paste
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
    setExtractError(null);
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const sections: string[] = [];
    if (reason.trim()) sections.push(`Reason for admission: ${reason.trim()}`);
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
    if (note.trim()) sections.push(`Other findings:\n${note.trim()}`);
    const intakeNote = sections.join("\n\n");
    if (!intakeNote || busy) return;
    const request: CreateCaseRequest = {
      intake_note: intakeNote,
      ...(name.trim() ? { name: name.trim() } : {}),
      ...(age.trim() ? { age: Number(age) } : {}),
      ...(sex ? { sex: sex as Sex } : {}),
    };
    onSubmit(request);
  }

  const hasContent =
    Boolean(
      name.trim() ||
        age.trim() ||
        sex ||
        reason.trim() ||
        hpi.trim() ||
        pmh.trim() ||
        meds.trim() ||
        allergies.trim() ||
        social.trim() ||
        family.trim() ||
        note.trim(),
    );

  const inputClass =
    "w-full rounded-[4px] border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20";

  const fieldLabel = "mb-1 block text-sm font-medium text-stone-700";

  return (
    <div className="mx-auto w-full max-w-2xl rounded-md border border-stone-200 bg-white p-8">
      <div className="mb-6 text-center">
        <h1 className="text-xl font-semibold text-stone-900">{t("intakeHeading")}</h1>
        <p className="mt-1 text-sm text-stone-500">{t("intakeIntro")}</p>
      </div>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-3">
          <label className="block">
            <span className={fieldLabel}>{t("nameLabel")}</span>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t("optional")}
              className={inputClass}
            />
          </label>
          <label className="block">
            <span className={fieldLabel}>{t("ageLabel")}</span>
            <input
              type="number"
              min="0"
              max="120"
              value={age}
              onChange={(e) => setAge(e.target.value)}
              placeholder={t("optional")}
              className={inputClass}
            />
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
            rows={5}
            placeholder={t("intakeNotePlaceholder")}
            className={inputClass}
          />
          {extracting && (
            <span className="mt-1 flex items-center gap-1.5 text-xs text-stone-700">
              <span className="inline-block h-3 w-3 animate-spin rounded-full border-2 border-stone-900 border-t-transparent" />
              {t("extractBusy")}
            </span>
          )}
          {extractError && <span className="mt-1 block text-xs text-red-600">{extractError}</span>}
        </label>

        <DictationBlock onTranscribed={(text) => void applyParsed(text)} disabled={busy} />

        <div className="flex gap-3">
          <button
            type="submit"
            disabled={busy || !hasContent}
            className="flex-1 rounded-[4px] bg-stone-900 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-stone-700 disabled:cursor-not-allowed disabled:bg-stone-300"
          >
            {busy ? t("creatingProfile") : t("createProfile")}
          </button>
          <button
            type="button"
            onClick={handleReset}
            disabled={busy}
            className="rounded-[4px] px-4 py-2.5 text-sm font-medium text-stone-600 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {t("resetForm")}
          </button>
        </div>
      </form>
    </div>
  );
}
