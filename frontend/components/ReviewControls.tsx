"use client";

import { useState, type FormEvent } from "react";
import { getReviewHistory, recordReview } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { ReviewAction, ReviewEvent } from "@/lib/types";
import { Disclosure } from "./chart";
import { formatPercent, formatTimestamp } from "./ui";

export function ReviewControls({ caseId, asOf, onSaved }: {
  caseId: string;
  asOf: string | null;
  onSaved: () => void;
}) {
  const { t, locale } = useI18n();
  const [action, setAction] = useState<ReviewAction>("review");
  const [operator, setOperator] = useState("");
  const [reason, setReason] = useState("");
  const [mi, setMi] = useState("");
  const [attention, setAttention] = useState("");
  const [status, setStatus] = useState<"idle" | "saving" | "saved" | "failed">("idle");

  const [history, setHistory] = useState<{ time: string | null; events: ReviewEvent[] } | null>(null);
  const actions = {
    review: t("reviewStart"), acknowledge: t("reviewAcknowledge"), escalate: t("reviewEscalate"),
    return_to_queue: t("reviewReturn"), left: t("reviewLeft"),
  };

  async function loadHistory() {
    try {
      setHistory({ time: asOf, events: await getReviewHistory(caseId, asOf) });
    } catch {
      setStatus("failed");
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStatus("saving");
    try {
      await recordReview(caseId, action, operator, reason, asOf, action === "acknowledge" ? {
        clinician_confirmed_mi: mi ? mi === "yes" : null,
        received_mi_attention: attention ? attention === "yes" : null,
      } : undefined);
      setStatus("saved");
      setReason("");
      setMi("");
      setAttention("");
      setHistory(null);
      onSaved();
    } catch {
      setStatus("failed");
    }
  }

  return (
    <Disclosure summary={t("reviewWorkflow")}>
      <form className="space-y-2 text-xs" onSubmit={submit}>
        <label className="block">
          {t("reviewAction")}
          <select className="mt-1 block w-full rounded border border-stone-300 p-1.5" value={action}
            onChange={(event) => setAction(event.target.value as ReviewAction)}>
            {Object.entries(actions).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        </label>
        <label className="block">
          {t("reviewOperator")}
          <input required maxLength={80} className="mt-1 block w-full rounded border border-stone-300 p-1.5"
            value={operator} onChange={(event) => setOperator(event.target.value)} />
        </label>
        <label className="block">
          {t("reviewReason")}
          <textarea required={action === "escalate" || action === "return_to_queue" || action === "left"}
            maxLength={500} rows={2} className="mt-1 block w-full rounded border border-stone-300 p-1.5"
            value={reason} onChange={(event) => setReason(event.target.value)} />
        </label>
        {action === "acknowledge" && ([
          { label: t("reviewMiOutcome"), value: mi, setValue: setMi },
          { label: t("reviewMiAttention"), value: attention, setValue: setAttention },
        ]).map(({ label, value, setValue }) => (
          <label key={label} className="block">
            {label}
            <select className="mt-1 block w-full rounded border border-stone-300 p-1.5" value={value}
              onChange={(event) => setValue(event.target.value)}>
              <option value="">{t("reviewUndocumented")}</option>
              <option value="yes">{t("reviewYes")}</option>
              <option value="no">{t("reviewNo")}</option>
            </select>
          </label>
        ))}
        <button type="submit" disabled={status === "saving"}
          className="rounded border border-stone-300 px-3 py-1.5 transition-colors hover:bg-stone-100 disabled:opacity-60">
          {t("reviewSave")}
        </button>
        {status === "saved" && <p role="status">{t("reviewSaved")}</p>}
        {status === "failed" && <p role="alert">{t("reviewFailed")}</p>}
      </form>
      <button type="button" onClick={() => void loadHistory()} className="mt-2 rounded border border-stone-300 px-2 py-1 text-xs hover:bg-stone-100">
        {t("reviewHistory")}
      </button>
      {history && history.time === asOf && (history.events.length ? (
        <ul className="mt-2 space-y-2 text-xs text-stone-700">
          {history.events.map((event, index) => (
            <li key={`${event.recorded_at}:${index}`}>
              <div>{actions[event.action]} · {event.operator_label} · {formatTimestamp(event.effective_at, locale)}</div>
              {event.reason && <p>{event.reason}</p>}
              {event.clinician_confirmed_mi != null && (
                <p>{t("reviewMiOutcome")} · {event.clinician_confirmed_mi ? t("reviewYes") : t("reviewNo")}</p>
              )}
              {event.received_mi_attention != null && (
                <p>{t("reviewMiAttention")} · {event.received_mi_attention ? t("reviewYes") : t("reviewNo")}</p>
              )}
              {event.model_probability !== null && (
                <p>{t("confidenceLabel")} {formatPercent(event.model_probability)}</p>
              )}
            </li>
          ))}
        </ul>
      ) : <p role="status" className="mt-1 text-xs">{t("reviewHistoryEmpty")}</p>)}
    </Disclosure>
  );
}
