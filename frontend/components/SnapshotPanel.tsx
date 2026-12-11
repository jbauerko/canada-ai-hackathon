"use client";

/** The recorded observations and model predictions available at the selected cutoff. */

import type { ModelPrediction, Snapshot, SnapshotLab } from "@/lib/types";
import type { TimeScrub } from "@/lib/useTimeScrub";
import { HIGH_RISK_DISPLAY } from "@/lib/flags";
import { useI18n } from "@/lib/i18n";
import { formatElapsedTime } from "@/lib/elapsedTime";
import { ChartSection } from "./chart";
import { formatPercent, pointsTone } from "./ui";

export const MODELS = [
  { id: "embedding", label: "scrubModelFull", color: "#1c1917", dash: undefined },
  { id: "embedding-narrow", label: "scrubModelNarrow", color: "#a8a29e", dash: "5 4" },
] as const;

const VITAL_LABEL: Record<string, string> = {
  hr: "HR",
  sbp: "SBP",
  dbp: "DBP",
  respiratory_rate: "RR",
  temperature: "Temp",
};
const VITAL_ORDER = ["hr", "sbp", "dbp", "respiratory_rate", "temperature"];
const TROPONIN = "High-sensitivity troponin I";

const words = (key: string) => key.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-stone-500">{title}</h3>
      {children}
    </div>
  );
}

function Chips({ items, empty }: { items: string[]; empty: string }) {
  if (items.length === 0) return <p className="text-sm text-stone-400">{empty}</p>;
  return (
    <ul className="flex flex-wrap gap-1.5">
      {items.map((item) => (
        <li key={item} className="rounded-[3px] border border-stone-200 bg-stone-50 px-1.5 py-0.5 text-xs text-stone-700">
          {item}
        </li>
      ))}
    </ul>
  );
}

function Labs({ labs }: { labs: SnapshotLab[] }) {
  const { t, locale } = useI18n();
  if (labs.length === 0) return <p className="text-sm text-stone-400">{t("scrubNone")}</p>;
  const ordered = [...labs].sort(
    (a, b) => Number(b.test_name === TROPONIN) - Number(a.test_name === TROPONIN) || a.collected_hours - b.collected_hours,
  );
  return (
    <ul className="space-y-1 text-sm">
      {ordered.map((lab, index) => (
        <li key={`${lab.test_name}-${lab.collected_hours}-${index}`} className="flex items-baseline gap-2">
          <span className={lab.test_name === TROPONIN ? "font-semibold text-stone-900" : "text-stone-700"}>
            {lab.test_name}
          </span>
          {lab.status === "resulted" ? (
            <span className="font-mono text-stone-900 motion-safe:animate-timeline-in">
              {lab.value} <span className="text-xs text-stone-500">{lab.unit}</span>
            </span>
          ) : (
            <span className="rounded-[3px] bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
              {t("scrubPending")}
            </span>
          )}
          <span className="ml-auto text-xs text-stone-400">
            {formatElapsedTime(lab.status === "resulted" ? lab.resulted_hours : lab.collected_hours, locale)}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Vitals({ snapshot }: { snapshot: Snapshot }) {
  const { t, locale } = useI18n();
  if (snapshot.vitals.length === 0) return <p className="text-sm text-stone-400">{t("scrubNone")}</p>;
  return (
    <table className="w-full text-left text-xs">
      <thead>
        <tr className="text-stone-400">
          <th className="pb-1 pr-2 font-medium" />
          {VITAL_ORDER.map((k) => (
            <th key={k} className="pb-1 pr-2 text-right font-medium">
              {VITAL_LABEL[k]}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="font-mono text-stone-800">
        {snapshot.vitals.map((row) => (
          <tr key={row.hours} className="motion-safe:animate-timeline-in">
            <td className="py-0.5 pr-2 font-sans text-stone-400">{formatElapsedTime(row.hours, locale)}</td>
            {VITAL_ORDER.map((k) => (
              <td key={k} className="py-0.5 pr-2 text-right">
                {row.values[k] ?? "–"}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function PredictionCard({
  model,
  prediction,
  flagged,
  large,
}: {
  model: (typeof MODELS)[number];
  prediction: ModelPrediction;
  flagged: boolean;
  large: boolean;
}) {
  const { t } = useI18n();
  // A 50%+ probability is the alarm tier: red over the ordinary blue accent.
  const high = prediction.probability >= HIGH_RISK_DISPLAY;
  const top = Object.entries(prediction.group_drivers)
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
    .slice(0, 3);
  const groups = top.map(([group, points]) => `${group} ${points >= 0 ? "+" : ""}${points.toFixed(1)}`).join(" · ");
  return (
    <li className={`rounded-md border ${large ? "border-stone-300 p-3" : "border-stone-200 p-2.5"}`}>
      {/* Fixed rows, so the card's height never depends on the verdict text or the groups line. */}
      <div className="flex items-center gap-2.5">
        <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: model.color }} />
        <span className="text-sm font-medium text-stone-700">{t(model.label)}</span>
      </div>
      <p
        className={`mt-1 font-semibold tracking-tight ${large ? "text-xl" : "text-base"} ${
          high ? "text-red-700" : flagged ? "text-blue-700" : "text-stone-800"
        }`}
      >
        {flagged ? t("verdictInvestigate") : t("verdictNotFlagged")}
      </p>
      <p className={`font-mono text-xs ${high ? "text-red-700" : "text-stone-500"}`}>
        {t("confidenceLabel")} {formatPercent(prediction.probability)}
      </p>
      {top.length > 0 && (
        <p className="mt-1 truncate text-xs text-stone-600" title={groups}>
          {top.map(([group, points], index) => (
            <span key={group}>
              {index > 0 && " · "}
              {group}{" "}
              <span className={`font-mono ${pointsTone(points)}`}>
                {`${points >= 0 ? "+" : ""}${points.toFixed(1)}`}
              </span>
            </span>
          ))}
        </p>
      )}
    </li>
  );
}

/** The embedding model's call, large; the narrow model always beside it (the
 *  panel keeps a stable footprint — agreement shows as a matching card, not a popup). */
function Predictions({ snapshot }: { snapshot: Snapshot }) {
  const find = (id: string): ModelPrediction | undefined => snapshot.predictions.find((x) => x.model === id);
  const embedding = find("embedding");
  const narrow = find("embedding-narrow");
  const disagreement = snapshot.disagreement;
  const decision = snapshot.decision;
  const [fullModel, narrowModel] = MODELS;
  // When both models scored the moment, the narrow card is always shown; its
  // call comes from the disagreement record (which exists whenever both scored).
  const narrowFlagged = snapshot.narrow_decision?.flagged ?? disagreement?.narrow_flagged ?? false;
  return (
    <ul className="space-y-2">
      {embedding && decision && (
        <PredictionCard model={fullModel} prediction={embedding} flagged={decision.flagged} large />
      )}
      {narrow && (
        <PredictionCard
          model={narrowModel}
          prediction={narrow}
          flagged={narrowFlagged}
          large={false}
        />
      )}
    </ul>
  );
}

/** The patient at the clock's moment: everything known by then. */
export function SnapshotData({ scrub }: { scrub: TimeScrub }) {
  const { t, locale } = useI18n();
  const snapshot = scrub.snapshot;
  if (!scrub.available || !snapshot) return null;
  return (
    <ChartSection
      label={t("scrubTitle")(formatElapsedTime(snapshot.hours, locale))}
      // Past the patient's last scored cutoff the moment cannot follow the
      // clock further; the note says so instead of implying it could.
      note={scrub.pastLastCutoff ? t("scrubLastScored") : t("scrubSubtitle")}
      className="lg:min-h-full"
    >
      <div className="space-y-4">
        <Block title={t("scrubComplaint")}>
          <p className="text-sm italic text-stone-700">{snapshot.complaint ?? t("scrubNone")}</p>
        </Block>
        <div className="grid gap-4 sm:grid-cols-2">
          <Block title={t("scrubReasons")}>
            <Chips items={snapshot.admission_reasons} empty={t("scrubNoneOnRecord")} />
          </Block>
          <Block title={t("scrubComorbidities")}>
            <Chips items={snapshot.comorbidities} empty={t("scrubNoneOnRecord")} />
          </Block>
        </div>
        <Block title={t("scrubVitals")}>
          <Vitals snapshot={snapshot} />
        </Block>
        <Block title={t("scrubLabs")}>
          <Labs labs={snapshot.labs} />
        </Block>
        <div className="grid gap-4 sm:grid-cols-2">
          <Block title={t("scrubEcg")}>
            {snapshot.ecgs.length === 0 ? (
              <p className="text-sm text-stone-400">{t("scrubNone")}</p>
            ) : (
              <ul className="space-y-1 text-sm text-stone-700">
                {snapshot.ecgs.map((ecg) => (
                  <li key={ecg.hours}>
                    <span className="text-xs text-stone-400">{formatElapsedTime(ecg.hours, locale)} · </span>
                    {Object.entries(ecg.findings)
                      .filter(([, v]) => v !== "Normal" && v !== "None")
                      .map(([k, v]) => `${words(k)}: ${v}`)
                      .join(", ") || "Normal"}
                  </li>
                ))}
              </ul>
            )}
          </Block>
          <Block title={t("scrubImaging")}>
            {snapshot.imaging.length === 0 ? (
              <p className="text-sm text-stone-400">{t("scrubNone")}</p>
            ) : (
              <ul className="space-y-1 text-sm text-stone-700">
                {snapshot.imaging.map((order) => (
                  <li key={order.order_id}>
                    {order.modality}
                    <span className="text-xs text-stone-400"> · {formatElapsedTime(order.hours, locale)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Block>
        </div>
      </div>
    </ChartSection>
  );
}

/** Each model's call at the slider's moment. */
export function SnapshotPredictions({ scrub }: { scrub: TimeScrub }) {
  const { t } = useI18n();
  const snapshot = scrub.snapshot;
  if (!scrub.available || !snapshot) return null;
  return (
    <ChartSection label={t("scrubPredictions")}>
      <Predictions snapshot={snapshot} />
    </ChartSection>
  );
}
