"use client";

/**
 * Empty-state intake card: shown when no patient case exists yet.
 * Collects an optional name/age/sex plus the required intake note.
 */

import { useState, type FormEvent } from "react";
import type { CreateCaseRequest, Sex } from "@/lib/types";

export function IntakeForm({
  onSubmit,
  busy,
}: {
  onSubmit: (request: CreateCaseRequest) => void;
  busy: boolean;
}) {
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
        <h1 className="text-xl font-semibold text-slate-900">New patient</h1>
        <p className="mt-1 text-sm text-slate-500">
          Start with an intake note. The profile will highlight risk factors and a first risk
          assessment, then grow as new information arrives.
        </p>
      </div>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">Name</span>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Optional"
              className={inputClass}
            />
          </label>
          <div className="grid grid-cols-2 gap-4">
            <label className="block">
              <span className="mb-1 block text-sm font-medium text-slate-700">Age</span>
              <input
                type="number"
                min="0"
                max="120"
                value={age}
                onChange={(e) => setAge(e.target.value)}
                placeholder="Optional"
                className={inputClass}
              />
            </label>
            <label className="block">
              <span className="mb-1 block text-sm font-medium text-slate-700">Sex</span>
              <select
                value={sex}
                onChange={(e) => setSex(e.target.value as "" | "male" | "female")}
                className={inputClass}
              >
                <option value="">Optional</option>
                <option value="male">Male</option>
                <option value="female">Female</option>
              </select>
            </label>
          </div>
        </div>
        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">
            Intake note <span className="text-red-600">*</span>
          </span>
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={6}
            required
            placeholder="Clinical intake note, e.g. chief complaint, history, medications, family history…"
            className={inputClass}
          />
        </label>
        <button
          type="submit"
          disabled={busy || !note.trim()}
          className="w-full rounded-lg bg-teal-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
        >
          {busy ? "Creating profile…" : "Create patient profile"}
        </button>
      </form>
    </div>
  );
}
