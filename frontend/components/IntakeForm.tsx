"use client";

/**
 * Empty-state intake card: shown when no patient case exists yet.
 * Collects an optional name/age/sex plus the required intake note. A shared
 * DictationBlock records or uploads audio and transcribes it into the note
 * — the clinician reviews and edits before creating the profile.
 */

import { useState, type FormEvent } from "react";
import type { CreateCaseRequest, Sex } from "@/lib/types";
import { useI18n } from "@/lib/i18n";
import { DictationBlock } from "@/components/DictationBlock";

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
  const [note, setNote] = useState("");

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmed = note.trim();
    if (!trimmed || busy) return;
    const request: CreateCaseRequest = {
      intake_note: trimmed,
      ...(name.trim() ? { name: name.trim() } : {}),
      ...(age.trim() ? { age: Number(age) } : {}),
      ...(sex ? { sex: sex as Sex } : {}),
    };
    onSubmit(request);
  }

  const inputClass =
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20";

  return (
    <div className="mx-auto w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
      <div className="mb-6 text-center">
        <h1 className="text-xl font-semibold text-slate-900">{t("intakeHeading")}</h1>
        <p className="mt-1 text-sm text-slate-500">{t("intakeIntro")}</p>
      </div>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">{t("nameLabel")}</span>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={t("optional")}
              className={inputClass}
            />
          </label>
          <div className="grid grid-cols-2 gap-4">
            <label className="block">
              <span className="mb-1 block text-sm font-medium text-slate-700">{t("ageLabel")}</span>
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
              <span className="mb-1 block text-sm font-medium text-slate-700">{t("sexLabel")}</span>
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
        </div>

        {/* Dictation: record or upload audio → transcript fills the note field. */}
        <DictationBlock
          onTranscribed={(text) => setNote((prev) => (prev.trim() ? `${prev}\n\n${text}` : text))}
          disabled={busy}
        />

        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">
            {t("intakeNoteLabel")} <span className="text-red-600">*</span>
          </span>
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={6}
            required
            placeholder={t("intakeNotePlaceholder")}
            className={inputClass}
          />
        </label>
        <button
          type="submit"
          disabled={busy || !note.trim()}
          className="w-full rounded-lg bg-teal-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
        >
          {busy ? t("creatingProfile") : t("createProfile")}
        </button>
      </form>
    </div>
  );
}
