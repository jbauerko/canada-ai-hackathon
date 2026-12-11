"use client";

/**
 * Right-click menu for a patient row: flag for review (a clinician escalation, which the queue ranks above
 * everything and the guidance model is told about), edit the chart's basics, or delete the chart.
 */

import { useEffect, useRef, useState, type FormEvent } from "react";
import { deletePatient, getCase, recordReview, updatePatient } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { PatientSummary } from "@/lib/types";

export type PatientChange = "edited" | "flagged" | "deleted";
export interface PatientMenuTarget { x: number; y: number; patient: PatientSummary; flagged: boolean }

const OPERATOR_KEY = "second-look-operator";
const input = "w-full rounded-md border border-stone-200 bg-stone-50/70 px-3 py-2 text-sm text-stone-900 focus:border-stone-600 focus:bg-white focus:outline-none focus:ring-2 focus:ring-stone-900/15";
const label = "mb-1 block text-sm font-medium text-stone-700";

function readOperator() {
  try { return window.localStorage.getItem(OPERATOR_KEY) ?? ""; } catch { return ""; }
}

export function PatientContextMenu({ target, asOf, onClose, onChanged }: {
  target: PatientMenuTarget | null;
  asOf: string | null;
  onClose: () => void;
  onChanged: (caseId: string, change: PatientChange) => void;
}) {
  const { t } = useI18n();
  const [dialog, setDialog] = useState<"flag" | "edit" | "delete" | null>(null);
  const [subject, setSubject] = useState<{ patient: PatientSummary; flagged: boolean } | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Form state.
  const [reason, setReason] = useState("");
  const [operator, setOperator] = useState("");
  const [name, setName] = useState("");
  const [age, setAge] = useState("");
  const [sex, setSex] = useState<string>("");
  const [complaint, setComplaint] = useState("");
  const [weight, setWeight] = useState("");
  const [height, setHeight] = useState("");
  const [original, setOriginal] = useState<Record<string, string> | null>(null);

  // Close the floating menu on any outside press, Escape, scroll or resize.
  useEffect(() => {
    if (!target) return;
    const close = (event: Event) => {
      if (event.type === "keydown" && (event as KeyboardEvent).key !== "Escape") return;
      if (event.type === "pointerdown" && menuRef.current?.contains(event.target as Node)) return;
      onClose();
    };
    window.addEventListener("pointerdown", close);
    window.addEventListener("keydown", close);
    window.addEventListener("resize", close);
    window.addEventListener("scroll", close, true);
    return () => {
      window.removeEventListener("pointerdown", close);
      window.removeEventListener("keydown", close);
      window.removeEventListener("resize", close);
      window.removeEventListener("scroll", close, true);
    };
  }, [target, onClose]);

  function open(kind: "flag" | "edit" | "delete") {
    if (!target) return;
    setSubject({ patient: target.patient, flagged: target.flagged });
    setError(null);
    setReason("");
    setOperator(readOperator());
    setOriginal(null);
    setDialog(kind);
    onClose();
    queueMicrotask(() => dialogRef.current?.showModal());
    if (kind === "edit") void loadForEdit(target.patient);
  }

  async function loadForEdit(patient: PatientSummary) {
    try {
      const chart = await getCase(patient.case_id);
      const values = {
        name: chart.profile.name ?? "", age: chart.profile.age == null ? "" : String(chart.profile.age),
        sex: chart.profile.sex ?? "", complaint: chart.presenting_complaint ?? "",
        weight: chart.measurements?.weight_kg == null ? "" : String(chart.measurements.weight_kg),
        height: chart.measurements?.height_cm == null ? "" : String(chart.measurements.height_cm),
      };
      setName(values.name); setAge(values.age); setSex(values.sex); setComplaint(values.complaint);
      setWeight(values.weight); setHeight(values.height);
      setOriginal(values);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("patientMenuError"));
    }
  }

  function finish(change: PatientChange) {
    dialogRef.current?.close();
    setDialog(null);
    if (subject) onChanged(subject.patient.case_id, change);
  }

  async function unflag() {
    if (!target) return;
    const { patient } = target;
    onClose();
    try {
      await recordReview(patient.case_id, "return_to_queue", operator || readOperator() || "Clinician",
        t("patientMenuUnflagReason"), asOf);
      onChanged(patient.case_id, "flagged");
    } catch { /* The queue refresh below shows the unchanged state. */ onChanged(patient.case_id, "flagged"); }
  }

  async function submitFlag(event: FormEvent) {
    event.preventDefault();
    if (!subject || !reason.trim()) return;
    setBusy(true); setError(null);
    try {
      const who = operator.trim() || "Clinician";
      try { window.localStorage.setItem(OPERATOR_KEY, who); } catch { /* optional */ }
      await recordReview(subject.patient.case_id, "escalate", who, reason.trim(), asOf);
      finish("flagged");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("patientMenuError"));
    } finally { setBusy(false); }
  }

  async function submitEdit(event: FormEvent) {
    event.preventDefault();
    if (!subject || !original) return;
    const body: Record<string, unknown> = {};
    if (name !== original.name) body.name = name.trim() || null;
    if (age !== original.age) body.age = age === "" ? null : Number(age);
    if (sex !== original.sex) body.sex = sex || null;
    if (complaint !== original.complaint) body.complaint = complaint.trim() || null;
    if (weight !== original.weight) body.weight_kg = weight === "" ? null : Number(weight);
    if (height !== original.height) body.height_cm = height === "" ? null : Number(height);
    if (Object.keys(body).length === 0) { finish("edited"); return; }
    setBusy(true); setError(null);
    try {
      await updatePatient(subject.patient.case_id, body);
      finish("edited");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("patientMenuError"));
    } finally { setBusy(false); }
  }

  async function confirmDelete() {
    if (!subject) return;
    setBusy(true); setError(null);
    try {
      await deletePatient(subject.patient.case_id);
      finish("deleted");
    } catch (err) {
      setError(err instanceof Error ? err.message : t("patientMenuError"));
    } finally { setBusy(false); }
  }

  const bmi = Number(weight) > 0 && Number(height) > 0 ? (Number(weight) / (Number(height) / 100) ** 2).toFixed(1) : "";
  const title = subject?.patient.name ?? subject?.patient.summary ?? t("unnamedPatient");
  const item = "block w-full px-3 py-1.5 text-left text-sm text-stone-800 hover:bg-stone-100 focus-visible:bg-stone-100 focus:outline-none";
  const button = "rounded border border-stone-300 px-3 py-1.5 text-sm font-medium text-stone-800 hover:bg-stone-100 disabled:opacity-50";
  const primary = "rounded bg-stone-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-stone-700 disabled:opacity-50";

  return (
    <>
      {target && (
        <div ref={menuRef} role="menu" aria-label={t("patientMenuLabel")}
          style={{ left: Math.min(target.x, window.innerWidth - 200), top: Math.min(target.y, window.innerHeight - 140) }}
          className="fixed z-50 w-48 rounded-md border border-stone-200 bg-white py-1 shadow-lg">
          {target.flagged
            ? <button type="button" role="menuitem" className={item} onClick={() => void unflag()}>{t("patientMenuUnflag")}</button>
            : <button type="button" role="menuitem" className={item} onClick={() => open("flag")}>{t("patientMenuFlag")}</button>}
          <button type="button" role="menuitem" className={item} onClick={() => open("edit")}>{t("patientMenuEdit")}</button>
          <div className="my-1 border-t border-stone-200" />
          <button type="button" role="menuitem" className={`${item} text-red-700`} onClick={() => open("delete")}>{t("patientMenuDelete")}</button>
        </div>
      )}
      <dialog ref={dialogRef} onClose={() => setDialog(null)} onCancel={(event) => { if (busy) event.preventDefault(); }}
        className="m-auto w-[calc(100%-2rem)] max-w-md rounded-lg border border-stone-200 bg-white p-5 shadow-xl backdrop:bg-stone-900/40">
        {dialog === "flag" && (
          <form onSubmit={submitFlag} className="space-y-4">
            <h2 className="text-base font-semibold">{t("patientMenuFlag")} · {title}</h2>
            <p className="text-sm text-stone-700">{t("patientMenuFlagHelp")}</p>
            <label className="block"><span className={label}>{t("patientMenuReason")}</span>
              <textarea required rows={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} className={input} /></label>
            <label className="block"><span className={label}>{t("patientMenuOperator")}</span>
              <input value={operator} maxLength={80} onChange={(e) => setOperator(e.target.value)} placeholder="Clinician" className={input} /></label>
            {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" className={button} disabled={busy} onClick={() => dialogRef.current?.close()}>{t("cancel")}</button>
              <button type="submit" className={primary} disabled={busy || !reason.trim()}>{t("patientMenuFlagConfirm")}</button>
            </div>
          </form>
        )}
        {dialog === "edit" && (
          <form onSubmit={submitEdit} className="space-y-3">
            <h2 className="text-base font-semibold">{t("patientMenuEdit")}</h2>
            <label className="block"><span className={label}>{t("nameLabel")}</span>
              <input value={name} onChange={(e) => setName(e.target.value)} disabled={!original} className={input} /></label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block"><span className={label}>{t("ageLabel")}</span>
                <input type="number" min="0" max="130" value={age} onChange={(e) => setAge(e.target.value)} disabled={!original} className={input} /></label>
              <label className="block"><span className={label}>{t("sexLabel")}</span>
                <select value={sex} onChange={(e) => setSex(e.target.value)} disabled={!original} className={input}>
                  <option value="">{t("optional")}</option>
                  <option value="male">{t("male")}</option>
                  <option value="female">{t("female")}</option>
                </select></label>
            </div>
            <label className="block"><span className={label}>{t("triageComplaint")}</span>
              <input value={complaint} maxLength={500} onChange={(e) => setComplaint(e.target.value)} disabled={!original} className={input} /></label>
            <div className="grid grid-cols-3 gap-3">
              <label className="block"><span className={label}>{t("weightLabel")} (kg)</span>
                <input type="number" step="any" min="1" max="500" value={weight} onChange={(e) => setWeight(e.target.value)} disabled={!original} className={input} /></label>
              <label className="block"><span className={label}>{t("heightLabel")} (cm)</span>
                <input type="number" step="any" min="30" max="250" value={height} onChange={(e) => setHeight(e.target.value)} disabled={!original} className={input} /></label>
              <label className="block"><span className={label}>{t("bmiLabel")}</span>
                <input readOnly tabIndex={-1} value={bmi} placeholder="—" className={`${input} bg-stone-100`} /></label>
            </div>
            <p className="text-xs text-stone-500">{t("patientMenuEditHelp")}</p>
            {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" className={button} disabled={busy} onClick={() => dialogRef.current?.close()}>{t("cancel")}</button>
              <button type="submit" className={primary} disabled={busy || !original}>{t("patientMenuSave")}</button>
            </div>
          </form>
        )}
        {dialog === "delete" && (
          <div className="space-y-4">
            <h2 className="text-base font-semibold">{t("patientMenuDelete")} · {title}</h2>
            <p className="text-sm text-stone-700">{t("patientMenuDeleteHelp")}</p>
            {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
            <div className="flex justify-end gap-2">
              <button type="button" className={button} disabled={busy} onClick={() => dialogRef.current?.close()}>{t("cancel")}</button>
              <button type="button" className="rounded bg-red-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-800 disabled:opacity-50"
                disabled={busy} onClick={() => void confirmDelete()}>{t("patientMenuDeleteConfirm")}</button>
            </div>
          </div>
        )}
      </dialog>
    </>
  );
}
