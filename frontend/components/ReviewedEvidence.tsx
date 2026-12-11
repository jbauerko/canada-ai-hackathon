"use client";

import { useState, type FormEvent } from "react";
import { getEvidenceOptions, saveReviewedEvidence } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { ReviewedEvidence as Evidence } from "@/lib/types";

const fieldClass = "mt-1 block w-full rounded border border-stone-300 p-1.5";

export function ReviewedEvidence({ caseId, onSaved }: { caseId: string; onSaved: () => void }) {
  const { t } = useI18n();
  const [options, setOptions] = useState<Awaited<ReturnType<typeof getEvidenceOptions>> | null>(null);
  const [kind, setKind] = useState<"lab" | "ecg">("lab");
  const [lab, setLab] = useState("High-sensitivity troponin I");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const time = (value: FormDataEntryValue | null) => new Date(String(value)).toISOString();

  async function open() {
    if (options || busy) return;
    setBusy(true);
    try {
      setOptions(await getEvidenceOptions());
      setMessage("");
    } catch {
      setMessage(t("reviewFailed"));
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setMessage("");
    try {
      const evidence: Evidence = kind === "lab" ? {
        kind, result_id: String(form.get("result_id")), test_name: lab, value: Number(form.get("value")),
        collected_at: time(form.get("collection")), resulted_at: time(form.get("result")),
      } : {
        kind, performed_at: time(form.get("performed")), findings: Object.fromEntries(
          Object.keys(options?.ecg ?? {}).flatMap((field) => {
            const finding = form.get(field);
            return finding ? [[field, String(finding)]] : [];
          }),
        ),
      };
      await saveReviewedEvidence(caseId, evidence);
      setMessage(t("scorePending"));
      onSaved();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : t("reviewFailed"));
    } finally {
      setBusy(false);
    }
  }

  if (!options) return (
    <div className="text-xs">
      <button type="button" disabled={busy} onClick={() => void open()} className="rounded border border-stone-300 px-3 py-1.5 hover:bg-stone-100">
        {t("reviewAddEvidence")}
      </button>
      {message && <p role="status">{message}</p>}
    </div>
  );

  return (
    <form className="space-y-2 text-xs" onSubmit={submit}>
      <label className="block">{t("reviewEvidenceType")}
        <select className={fieldClass} value={kind} onChange={(event) => setKind(event.target.value as "lab" | "ecg")}>
          <option value="lab">{t("scrubLabs")}</option>
          <option value="ecg">{t("scrubEcg")}</option>
        </select>
      </label>
      {kind === "lab" ? (
        <>
          <label className="block">{t("reviewLabTest")}
            <select className={fieldClass} value={lab} onChange={(event) => setLab(event.target.value)}>
              {Object.keys(options.labs).map((test) => <option key={test}>{test}</option>)}
            </select>
          </label>
          <label className="block">{t("reviewResultId")}<input name="result_id" required maxLength={100} className={fieldClass} /></label>
          <label className="block">{t("reviewResultValue")} ({options.labs[lab]})
            <input name="value" required type="number" step="any" className={fieldClass} />
          </label>
          <label className="block">{t("reviewCollectedAt")}<input name="collection" required type="datetime-local" className={fieldClass} /></label>
          <label className="block">{t("reviewResultedAt")}<input name="result" required type="datetime-local" className={fieldClass} /></label>
        </>
      ) : (
        <>
          <label className="block">{t("reviewEcgAt")}<input name="performed" required type="datetime-local" className={fieldClass} /></label>
          {Object.entries(options.ecg).map(([field, values]) => (
            <label key={field} className="block">{field.replaceAll("_", " ")}
              <select name={field} className={fieldClass} defaultValue="">
                <option value="">{t("unknownValue")}</option>
                {values.map((value) => <option key={value}>{value}</option>)}
              </select>
            </label>
          ))}
        </>
      )}
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className="rounded border border-stone-300 px-3 py-1.5 hover:bg-stone-100 disabled:opacity-50">
          {t("reviewSave")}
        </button>
        <button type="button" onClick={() => setOptions(null)} className="rounded px-3 py-1.5 hover:bg-stone-100">
          {t("dismiss")}
        </button>
      </div>
      {message && <p role="status">{message}</p>}
    </form>
  );
}
