"use client";

import { useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { downloadClinicalReport, textClinicalExport, textClinicalPdf, type ClinicalReport } from "@/lib/api";
import { BASELINE_MODEL } from "@/lib/baseline";
import { useI18n } from "@/lib/i18n";
import type { Translator } from "@/lib/i18n";
import { riskFactorTerms } from "@/lib/i18n/terms";
import type { Disagreement, Guidance, ModelPrediction, PatientCase, RiskAssessment, Snapshot } from "@/lib/types";
import { formatTimestamp } from "./ui";
import { SkeletonText } from "./Skeleton";

interface PatientExportProps {
  patient: PatientCase;
  brief: string | null;
  /** The model's brief is still generating: everything that carries it waits, showing skeletons. */
  briefLoading?: boolean;
  asOf: string | null;
  snapshot: Snapshot | null;
  risks: RiskAssessment[];
  disagreement?: Disagreement | null;
  trajectory: ModelPrediction[];
  guidance: Guidance | null;
  busy: boolean;
}

const VITAL_LABELS = {
  sbp: ["triageSystolic", "mmHg"],
  dbp: ["triageDiastolic", "mmHg"],
  hr: ["hrLabel", "bpm"],
  respiratory_rate: ["rrLabel", "breaths/min"],
  temperature: ["tempLabel", "°C"],
  oxygen_saturation: ["spo2Label", "%"],
} as const;

function modelLabel(model: string, t: Translator) {
  if (model === "embedding") return t("scrubModelFull");
  if (model === "embedding-narrow") return t("scrubModelNarrow");
  if (model === "base-unmasked") return t("scrubLegendBaseline");
  return model;
}

/** The report's text with its emphasis kept: <strong> runs become ** markers, which the
 * PDF renderer turns back into bold — plain textContent would flatten them away. */
function markedText(node: Node): string {
  if (node instanceof Text) return node.data;
  if (!(node instanceof Element)) return "";
  const text = Array.from(node.childNodes).map(markedText).join("");
  return node.tagName === "STRONG" || node.tagName === "B" ? `**${text}**` : text;
}

/** One row of a side-by-side model table: each model's value in its own column, N/A where
 * it has none, and the higher value bolded when there is more than one to compare. */
function sideBySide(cells: ({ text: string; value: number } | null)[], t: Translator): ReactNode[] {
  const present = cells.filter((cell): cell is { text: string; value: number } => cell !== null);
  const higher = present.length > 1 ? Math.max(...present.map((cell) => cell.value)) : null;
  return cells.map((cell) => cell === null
    ? t("exportNotApplicable")
    : cell.value === higher ? <strong>{cell.text}</strong> : cell.text);
}

/** FirstName_LastName_ClinicalHandoff.pdf; letters and digits only so the name is safe on any OS. */
function handoffFilename(name: string | null | undefined) {
  const words = (name ?? "").normalize("NFC").split(/[\s,]+/)
    .map((word) => word.replace(/[^\p{L}\p{N}-]/gu, "")).filter(Boolean);
  return `${[...words, "ClinicalHandoff"].join("_")}.pdf`;
}

function percent(value: number, locale: string) {
  return Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 1 }).format(value);
}

function ReportSection({ title, children }: { title: string; children: ReactNode }) {
  return <section><h2>{title}</h2>{children}</section>;
}

function ReportTable({ headers, rows }: { headers: string[]; rows: ReactNode[][] }) {
  return (
    <table>
      <thead><tr>{headers.map((value) => <th key={value} scope="col">{value}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={i}>{row.map((value, j) => <td key={j}>{value}</td>)}</tr>)}</tbody>
    </table>
  );
}

export function PatientExport({
  patient, brief, briefLoading = false, asOf, snapshot, risks, disagreement, trajectory, guidance, busy,
}: PatientExportProps) {
  const { t, locale } = useI18n();
  const [clipboard, setClipboard] = useState<"idle" | "copied" | "manual">("idle");
  const [textKind, setTextKind] = useState<"summary" | "report" | "pdf">("summary");
  const [phone, setPhone] = useState("");
  const [sending, setSending] = useState(false);
  const [receipt, setReceipt] = useState<{ queued: number; total: number } | null>(null);
  const [textError, setTextError] = useState("");
  const [downloadState, setDownloadState] = useState<"idle" | "busy" | "error">("idle");
  // null = not edited yet: the preview follows the live handoff (so a brief that lands after opening is in it).
  const [draft, setDraft] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const copyDialogRef = useRef<HTMLDialogElement>(null);
  const draftRef = useRef<HTMLTextAreaElement>(null);
  const reportRef = useRef<HTMLElement>(null);
  // One instance serves every patient; the parent keys it by case, so switching
  // patients remounts a fresh panel — no per-patient state to reset by hand.
  const { profile } = patient;
  const name = profile.name ?? t("unnamedPatient");
  const factors = patient.risk_factors.filter(({ present, quote }) => present || quote);
  const factorLabel = (key: string, fallback: string) => riskFactorTerms[locale][key] ?? fallback;
  const demographics = [
    profile.age == null ? null : t("ageYears")(profile.age),
    profile.sex ? t(profile.sex) : null,
  ].filter(Boolean).join(" · ");
  const header = brief || demographics || t("ageSexUnknown");
  const clinicalTime = asOf ?? snapshot?.as_of_time;
  const complaint = snapshot?.complaint ?? patient.presenting_complaint;
  const riskLines = risks.map((risk) =>
    `${modelLabel(risk.model, t)}: ${percent(risk.score, locale)} · ${formatTimestamp(risk.assessed_at, locale)}`);
  const documented = factors.filter(({ present }) => present).map(({ key, label, value }) =>
    value ? `${factorLabel(key, label)} (${value})` : factorLabel(key, label));
  const recordedEvidence = Object.entries(snapshot?.driver_values ?? {});
  const latestVitals = snapshot?.vitals.at(-1);
  const latestEcg = snapshot?.ecgs.at(-1);
  const troponin = snapshot?.labs
    .filter((lab) => lab.status === "resulted" && lab.test_name.toLowerCase().includes("troponin"))
    .at(-1);
  const vitalText = (values: Record<string, unknown>) => Object.entries(values).map(([key, value]) => {
    const vital = VITAL_LABELS[key as keyof typeof VITAL_LABELS];
    return vital ? `${t(vital[0])}: ${value} ${vital[1]}` : `${key}: ${value}`;
  }).join(" · ");
  const ecgText = (findings: Record<string, unknown>) => Object.entries(findings)
    .map(([label, value]) => `${label.replaceAll("_", " ")}: ${value}`).join(" · ");
  // At a glance: only what this visit needs. Chart-level history (medications, full vitals and lab
  // tables) lives in the patient management system and stays out of the handoff.
  const flagLine = disagreement?.threshold ?? 0.1;
  const flagged = risks.some((risk) => risk.score >= flagLine);
  const resultedTroponins = (snapshot?.labs ?? []).filter(
    (lab) => lab.status === "resulted" && lab.test_name.toLowerCase().includes("troponin"));
  const abnormalVitals = latestVitals ? Object.entries(latestVitals.values).filter(([key, value]) => {
    const n = Number(value);
    if (!Number.isFinite(n)) return false;
    return (key === "sbp" && (n < 90 || n > 180)) || (key === "hr" && (n < 50 || n > 100)) ||
      (key === "respiratory_rate" && n > 22) || (key === "temperature" && n >= 38) ||
      (key === "oxygen_saturation" && n < 94);
  }).map(([key, value]) => {
    const vital = VITAL_LABELS[key as keyof typeof VITAL_LABELS];
    return `${t(vital[0])} ${value} ${vital[1]}`;
  }) : [];
  const ecgAbnormal = latestEcg ? Object.entries(latestEcg.findings)
    .filter(([, value]) => value != null && !/^(unknown|none|normal|absent|no)$/i.test(String(value)))
    .map(([label, value]) => `${label.replaceAll("_", " ")}: ${value}`).join(", ") : "";
  const history = documented.slice(0, 6).join(", ");
  const drivers = (risks[0]?.drivers ?? []).slice(0, 3).map((driver) =>
    `${driver.feature} (${driver.contribution > 0 ? "+" : ""}${driver.contribution.toFixed(risks[0]?.driver_unit === "probability_points" ? 1 : 2)}${risks[0]?.driver_unit === "probability_points" ? " pp" : ""})`);
  const guidanceLead = guidance?.narrative.replace(/\s*\[\d+\]/g, "").split(/(?<=[.!?])\s/)[0]?.trim();
  const findings = [
    resultedTroponins.length > 0 && `${resultedTroponins[0].test_name}: ${resultedTroponins.map((lab) => lab.value).join(" → ")} ${resultedTroponins[0].unit}`,
    ecgAbnormal && `${t("scrubEcg")}: ${ecgAbnormal}`,
    abnormalVitals.length > 0 && `${t("scrubVitals")}: ${abnormalVitals.join(", ")}`,
    history && `${t("glanceHistory")}: ${history}`,
  ].filter(Boolean) as string[];
  const actions = [
    flagged ? t("glanceActFlagged") : t("glanceActClear"),
    disagreement?.raises_flag && t("glanceActDisagree"),
    snapshot && snapshot.ecgs.length === 0 && t("glanceActNoEcg"),
    snapshot && resultedTroponins.length === 0 && t("glanceActNoTroponin"),
    guidanceLead && `${t("glanceGuideline")}: ${guidanceLead}`,
  ].filter(Boolean) as string[];
  const glance = [
    `${name} — ${header}`,
    clinicalTime && t("exportAsOf")(formatTimestamp(clinicalTime, locale)),
    complaint && `${t("scrubComplaint")}: ${complaint}`,
    `${t("glanceRisk")}: ${riskLines.length ? risks.map((risk) =>
      `${modelLabel(risk.model, t)} ${percent(risk.score, locale)}`).join(" · ") +
      ` — ${(flagged ? t("glanceAbove") : t("glanceBelow"))(percent(flagLine, locale))}` : t("scoreUnavailable")}`,
    drivers.length > 0 && `${t("glanceWhy")}: ${drivers.join(", ")}`,
    findings.length > 0 && `${t("glanceFindings")}:\n${findings.map((line) => `• ${line}`).join("\n")}`,
    `${t("glanceDo")}:\n${actions.map((line) => `• ${line}`).join("\n")}`,
  ].filter(Boolean) as string[];
  const handoff = glance.join("\n");
  const predictions = trajectory.filter((prediction) => snapshot && prediction.cutoff_hours <= snapshot.hours);
  // The model tables are side by side: one row per driver or per moment, one column per
  // model — never a Model column of its own — with N/A where a model has no value and the
  // higher value bolded in each row.
  const driverFeatures = [...new Set(risks.flatMap((risk) => risk.drivers.map((driver) => driver.feature)))];
  const driverRows = driverFeatures.map((feature) => [
    feature,
    ...sideBySide(risks.map((risk) => {
      const driver = risk.drivers.find((candidate) => candidate.feature === feature);
      return driver ? {
        text: `${driver.contribution > 0 ? "+" : ""}${driver.contribution.toFixed(2)} ${risk.driver_unit === "probability_points" ? "pp" : "log-odds"}`,
        value: driver.contribution,
      } : null;
    }), t),
  ]);
  // The table's bottom line, in place of the old per-model opinion paragraphs: each model's
  // total estimate with its confidence interval, the higher total bolded like every other row.
  const totalRow = [
    <strong key="total">{t("exportTotal")}</strong>,
    ...sideBySide(risks.map((risk) => ({
      text: `${percent(risk.score, locale)}${risk.ci_lower != null && risk.ci_upper != null
        ? ` (${percent(risk.ci_lower, locale)}–${percent(risk.ci_upper, locale)})`
        : ""}`,
      value: risk.score,
    })), t),
  ];
  const trendModels = [...new Set(predictions.map((prediction) => prediction.model))]
    .filter((model) => model !== BASELINE_MODEL); // the unmasked baseline stays a footnote, not a column
  const trendCutoffs = [...new Set(predictions.map((prediction) => prediction.cutoff_hours))].sort((a, b) => a - b);
  const trendRows = trendCutoffs.map((hours) => [
    `${hours.toFixed(2)} h`,
    ...sideBySide(trendModels.map((model) => {
      const prediction = predictions.find((candidate) => candidate.model === model && candidate.cutoff_hours === hours);
      return prediction ? { text: percent(prediction.probability, locale), value: prediction.probability } : null;
    }), t),
  ]);
  const baselinePrediction = predictions.findLast((prediction) => prediction.model === BASELINE_MODEL);

  // Copy opens an editable preview so the clinician sees, and can trim, exactly what lands on the clipboard.
  const shownDraft = draft ?? handoff;
  const draftWaiting = draft === null && briefLoading;
  function openCopy() {
    setDraft(null);
    setClipboard("idle");
    copyDialogRef.current?.showModal();
  }

  function copyDraft() {
    const fallback = () => {
      draftRef.current?.select();
      setClipboard(document.execCommand("copy") ? "copied" : "manual");
    };
    if (!navigator.clipboard) return fallback();
    void navigator.clipboard.writeText(shownDraft).then(() => setClipboard("copied"), fallback);
  }

  function print() {
    const title = document.title;
    const restore = () => { document.title = title; };
    window.addEventListener("afterprint", restore, { once: true });
    document.title = handoffFilename(profile.name).replace(/\.pdf$/, "");
    try {
      window.print();
    } catch (error) {
      window.removeEventListener("afterprint", restore);
      restore();
      throw error;
    }
  }

  // Both file and SMS exports use the same findings and order as the print view.
  function reportDocument(): ClinicalReport {
    const intro = [header, `${t("exportCaseId")}: ${patient.case_id}`];
    if (clinicalTime) intro.push(t("exportAsOf")(formatTimestamp(clinicalTime, locale)));
    if (demographics) intro.push(demographics);
    const sections = Array.from(reportRef.current?.querySelectorAll("section") ?? [], (section) => ({
      heading: section.querySelector("h2")?.textContent ?? "",
      lines: Array.from(section.querySelectorAll(":scope > p, :scope > table tr, :scope > ol li"), (item) => {
        if (item instanceof HTMLTableRowElement) {
          return Array.from(item.cells, (cell) =>
            cell.querySelector("p")
              ? Array.from(cell.querySelectorAll("p"), (line) => markedText(line).trim()).join(" · ")
              : markedText(cell).trim()).join(" | ");
        }
        if (item instanceof HTMLLIElement) {
          return Array.from(item.children, (child) => markedText(child).trim()).filter(Boolean).join("\n");
        }
        return markedText(item).trim() || "";
      }),
    }));
    return { title: t("exportReport"), subject: name, intro, sections };
  }

  async function download() {
    setDownloadState("busy");
    try {
      const file = await downloadClinicalReport(patient.case_id, reportDocument());
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = handoffFilename(profile.name);
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setDownloadState("idle");
    } catch {
      setDownloadState("error");
    }
  }

  function openText(kind: "summary" | "report" | "pdf") {
    setTextKind(kind);
    setPhone("");
    setReceipt(null);
    setTextError("");
    dialogRef.current?.showModal();
  }

  async function sendText() {
    const recipient = phone.replace(/[\s()-]/g, "");
    if (!/^\+[1-9][0-9]{7,14}$/.test(recipient)) {
      setTextError(t("exportPhoneInvalid"));
      return;
    }
    setSending(true);
    setTextError("");
    try {
      if (textKind === "pdf") {
        // The report's own PDF, attached to one picture message.
        setReceipt(await textClinicalPdf(patient.case_id, recipient, reportDocument()));
      } else {
        const report = textKind === "report" ? reportDocument() : null;
        const body = report ? [
          report.title, report.subject, report.intro.join("\n"),
          // SMS is plain text: the PDF's bold markers would only be noise.
          ...report.sections.map(({ heading, lines }) =>
            [heading, ...lines.map((line) => line.replaceAll("**", ""))].join("\n")),
        ].join("\n\n") : handoff;
        setReceipt(await textClinicalExport(patient.case_id, recipient, body));
      }
    } catch (error) {
      setTextError(error instanceof Error ? error.message : t("exportTextError"));
    } finally {
      setSending(false);
    }
  }

  const item = "block w-full whitespace-nowrap px-3 py-1.5 text-left text-sm text-stone-800 hover:bg-stone-100 focus-visible:bg-stone-100 disabled:opacity-50";
  const trigger = "rounded border border-stone-300 px-2.5 py-1.5 text-sm font-medium text-stone-800 hover:bg-stone-100 group-hover:bg-stone-100 group-focus-within:bg-stone-100";
  // Hover (or keyboard focus) opens the menu; the pt-1 wrapper keeps it open while the pointer crosses the gap.
  const menu = "invisible absolute left-0 top-full z-20 pt-1 opacity-0 group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100";
  const panel = "min-w-40 rounded border border-stone-200 bg-white py-1 shadow-lg";
  return (
    <div className="relative flex shrink-0 items-center gap-2">
      <div className="group relative">
        <button type="button" aria-haspopup="menu" className={trigger}>{t("exportSummary")} ▾</button>
        <div className={menu}><div role="menu" className={panel}>
          <button type="button" role="menuitem" disabled={busy} onClick={openCopy} className={item}>{t("exportCopy")}</button>
          <button type="button" role="menuitem" disabled={busy} onClick={() => openText("summary")} className={item}>{t("exportTextSummary")}</button>
        </div></div>
      </div>
      <div className="group relative">
        <button type="button" aria-haspopup="menu" className={trigger}>{t("exportFullReport")} ▾</button>
        <div className={menu}><div role="menu" className={panel}>
          <button type="button" role="menuitem" disabled={busy || briefLoading || downloadState === "busy"} onClick={download} className={item}>
            {t(downloadState === "busy" || briefLoading ? "exportPreparing" : "exportDownload")}
          </button>
          <button type="button" role="menuitem" disabled={busy || briefLoading} onClick={print} className={item}>{t("exportPrint")}</button>
          <button type="button" role="menuitem" disabled={busy} onClick={() => openText("pdf")} className={item}>{t("exportTextPdf")}</button>
        </div></div>
      </div>
      {downloadState === "error" && <p role="alert" className="absolute left-0 top-full z-10 mt-1 whitespace-nowrap rounded bg-white px-2 py-1 text-sm text-red-700 shadow">{t("exportDownloadError")}</p>}
      <dialog ref={copyDialogRef} aria-labelledby="patient-export-copy-title"
        className="m-auto w-[calc(100%-2rem)] max-w-2xl rounded-lg border border-stone-200 bg-white p-5 shadow-xl backdrop:bg-stone-900/40">
        <div className="space-y-3">
          <h2 id="patient-export-copy-title" className="text-base font-semibold">{t("exportSummary")}</h2>
          {draftWaiting ? (
            <div className="rounded border border-stone-200 p-3"><SkeletonText lines={10} /></div>
          ) : (
          <textarea ref={draftRef} value={shownDraft} onChange={(event) => { setDraft(event.target.value); setClipboard("idle"); }}
            aria-labelledby="patient-export-copy-title" rows={14} spellCheck={false}
            className="block w-full resize-y rounded border border-stone-300 p-3 font-mono text-sm leading-relaxed" />
          )}
          <div className="flex items-center justify-end gap-2">
            {clipboard === "copied" && <span role="status" className="mr-auto text-sm text-stone-600">{t("exportCopied")}</span>}
            {clipboard === "manual" && <span role="status" className="mr-auto text-sm text-stone-600">{t("exportManualCopy")}</span>}
            <button type="button" onClick={() => copyDialogRef.current?.close()}
              className="rounded border border-stone-300 px-2.5 py-1.5 text-sm font-medium text-stone-800 hover:bg-stone-100">
              {t("exportClose")}
            </button>
            <button type="button" onClick={copyDraft} disabled={draftWaiting}
              className="rounded bg-stone-900 disabled:opacity-50 px-3 py-1.5 text-sm font-medium text-white hover:bg-stone-700">
              {t("exportCopy")}
            </button>
          </div>
        </div>
      </dialog>
      <dialog ref={dialogRef} aria-labelledby="patient-export-text-title"
        onCancel={(event) => { if (sending) event.preventDefault(); }}
        className="m-auto w-[calc(100%-2rem)] max-w-md rounded-lg border border-stone-200 bg-white p-5 shadow-xl backdrop:bg-stone-900/40">
        <form onSubmit={(event) => { event.preventDefault(); void sendText(); }} className="space-y-4">
          <h2 id="patient-export-text-title" className="text-base font-semibold">
            {t(textKind === "summary" ? "exportTextSummary" : textKind === "pdf" ? "exportTextPdf" : "exportTextReport")}
          </h2>
          <p className="text-sm text-stone-700">{t(textKind === "summary"
            ? "exportTextSummaryHelp"
            : textKind === "pdf" ? "exportTextPdfHelp" : "exportTextReportHelp")}</p>
          <label className="block text-sm font-medium">
            {t("exportPhone")}
            <input type="tel" value={phone} onChange={(event) => setPhone(event.target.value)} required
              autoComplete="tel" placeholder="+14165550100" disabled={sending || receipt !== null}
              className="mt-1 block w-full rounded border border-stone-300 px-3 py-2" />
          </label>
          {textError && <p role="alert" className="text-sm text-red-700">{textError}</p>}
          {receipt && <p role="status" className={receipt.queued === receipt.total ? "text-sm text-stone-700" : "text-sm text-red-700"}>
            {t(receipt.queued === receipt.total ? "exportTextQueued" : "exportTextPartial")(receipt.queued, receipt.total)}
          </p>}
          <div className="flex justify-end gap-2">
            <button type="button" disabled={sending} onClick={() => dialogRef.current?.close()} className="rounded border border-stone-300 px-2.5 py-1.5 text-sm font-medium text-stone-800 hover:bg-stone-100 disabled:opacity-50">
              {t("exportClose")}
            </button>
            {receipt === null && <button type="submit" disabled={sending || busy || briefLoading}
              className="rounded bg-stone-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-stone-700 disabled:opacity-50">
              {t(sending ? "exportTextSending" : briefLoading ? "exportPreparing" : "exportTextSend")}
            </button>}
          </div>
        </form>
      </dialog>
      {typeof document !== "undefined" && createPortal(
        <article ref={reportRef} id="patient-print-report" lang={locale}>
          <header>
            <p className="report-kicker">{t("exportReport")}</p>
            <h1>{name}</h1>
            <p>{header}</p>
            <dl className="report-metadata">
              <dt>{t("exportCaseId")}</dt><dd>{patient.case_id}</dd>
              {clinicalTime && <><dt>{t("exportTime")}</dt><dd>{formatTimestamp(clinicalTime, locale)} ({clinicalTime})</dd></>}
              {demographics && <><dt>{t("scrubDemographics")}</dt><dd>{demographics}</dd></>}
            </dl>
          </header>
          <ReportSection title={t("glanceTitle")}>
            {glance.slice(2).map((line, i) => <p key={i} className="report-text">{line}</p>)}
          </ReportSection>
          <ReportSection title={t("scrubComplaint")}>
            <p className="report-text">{complaint || t("scrubNone")}</p>
            {!!snapshot?.admission_reasons.length && <p>{t("scrubReasons")}: {snapshot.admission_reasons.join(", ")}</p>}
            {!!snapshot?.comorbidities.length && <p>{t("scrubComorbidities")}: {snapshot.comorbidities.join(", ")}</p>}
          </ReportSection>
          <ReportSection title={t("exportFactors")}>
            {factors.length ? <ReportTable headers={[t("exportFinding"), t("exportEvidence")]}
              rows={factors.map(({ key, label, value, present, quote }) => [
                <><strong>{factorLabel(key, label)}</strong>{!present && ` · ${t("exportNegative")}`}</>,
                // The verbatim quote is the evidence; the factor's value only restates it. It
                // stands in alone when no quote exists (table-derived factors carry no note).
                quote ? <p className="report-text">“{quote}”</p> : value ? <p>{value}</p> : null,
              ])} /> : <p>{t("noDocumentedFactors")}</p>}
          </ReportSection>
          <ReportSection title={t("scrubPredictions")}>
            {risks.length ? <>
              <p>{t("reviewClinicalNotice")}</p>
              {disagreement?.raises_flag && <p>{t("exportDisagreement")}</p>}
              <ReportTable headers={[t("topDrivers"), ...risks.map((risk) => modelLabel(risk.model, t))]}
                rows={[...driverRows, totalRow]} />
            </> : <p>{t("scoreUnavailable")}</p>}
          </ReportSection>
          {recordedEvidence.length > 0 && <ReportSection title={t("exportEvidence")}>
            {recordedEvidence.map(([label, value]) => <p key={label}><strong>{label}:</strong> {value}</p>)}
          </ReportSection>}
          {snapshot && <>
            <ReportSection title={t("scrubVitals")}>
              {snapshot.vitals.length ? <ReportTable headers={[t("scrubSliderLabel"), t("exportFinding")]}
                rows={snapshot.vitals.map(({ hours, values }) => [
                  hours.toFixed(2) + " h",
                  vitalText(values),
                ])} /> : <p>{t("scrubNone")}</p>}
            </ReportSection>
            <ReportSection title={t("scrubLabs")}>
              {snapshot.labs.length ? <ReportTable headers={[t("exportFinding"), t("exportCollected"), t("exportResult")]}
                rows={snapshot.labs.map((lab) => [
                  lab.test_name, `${lab.collected_hours.toFixed(2)} h`,
                  lab.status === "resulted" ? `${lab.value} ${lab.unit} · ${lab.resulted_hours.toFixed(2)} h` : t("scrubPending"),
                ])} /> : <p>{t("scrubNone")}</p>}
            </ReportSection>
            <ReportSection title={t("scrubEcg")}>
              {snapshot.ecgs.length ? <ReportTable headers={[t("scrubSliderLabel"), t("ecgLabel")]}
                rows={snapshot.ecgs.map(({ hours, findings }) => [`${hours.toFixed(2)} h`,
                  ecgText(findings),
                ])} /> : <p>{t("scrubNone")}</p>}
            </ReportSection>
            <ReportSection title={t("scrubImaging")}>
              {snapshot.imaging.length ? <ReportTable headers={[t("scrubSliderLabel"), t("exportFinding")]}
                rows={snapshot.imaging.map(({ hours, modality, order_id }) => [`${hours.toFixed(2)} h`, `${modality} (${order_id})`])}
              /> : <p>{t("scrubNone")}</p>}
            </ReportSection>
          </>}
          {predictions.length > 0 && <ReportSection title={t("scrubTrend")}>
            {trendModels.length > 0 && <ReportTable headers={[t("scrubSliderLabel"), ...trendModels.map((model) => modelLabel(model, t))]}
              rows={trendRows} />}
            {baselinePrediction && <p className="report-text">
              {modelLabel(baselinePrediction.model, t)}: {percent(baselinePrediction.probability, locale)} · {baselinePrediction.cutoff_hours.toFixed(2)} h
            </p>}
          </ReportSection>}
          {guidance?.citations.length ? <ReportSection title={t("guidanceTitle")}>
            <p className="report-text">{guidance.narrative}</p>
            <ol>{guidance.citations.map((citation, i) => <li key={i}>
              <strong>{citation.source} · {citation.section}</strong>
              <p className="report-text">“{citation.quote}”</p>
              {citation.url && <p className="report-url">{citation.url}</p>}
            </li>)}</ol>
          </ReportSection> : null}
        </article>,
        document.body,
      )}
    </div>
  );
}
