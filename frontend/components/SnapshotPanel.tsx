"use client";

/** The recorded observations and model predictions available at the selected cutoff. */

import type { ModelPrediction, Snapshot, SnapshotLab } from "@/lib/types";
import type { TimeScrub } from "@/lib/useTimeScrub";
import { HIGH_RISK_DISPLAY } from "@/lib/flags";
import { useI18n } from "@/lib/i18n";
import { formatElapsedTime, formatElapsedShort, PATIENT_RECORD_HOURS } from "@/lib/elapsedTime";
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
  const { t } = useI18n();
  if (labs.length === 0) return <p className="text-sm text-stone-400">{t("scrubNone")}</p>;

  // Serial draws (troponin every few hours) collapse into one block per
  // analyte instead of repeating the test name per line; troponin stays
  // first, everything else follows its earliest collection.
  const groups = new Map<string, SnapshotLab[]>();
  for (const lab of labs) {
    const bucket = groups.get(lab.test_name) ?? [];
    bucket.push(lab);
    groups.set(lab.test_name, bucket);
  }
  const names = [...groups.keys()].sort((a, b) => {
    const troponinFirst = Number(b === TROPONIN) - Number(a === TROPONIN);
    if (troponinFirst !== 0) return troponinFirst;
    const earliest = (name: string) => Math.min(...(groups.get(name) ?? []).map((l) => l.collected_hours));
    return earliest(a) - earliest(b);
  });
  for (const bucket of groups.values()) bucket.sort((a, b) => a.collected_hours - b.collected_hours);

  const pending = () => (
    <span className="rounded-[3px] bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
      {t("scrubPending")}
    </span>
  );

  return (
    <ul className="grid grid-cols-1 gap-x-4 gap-y-2 text-sm sm:grid-cols-3">
      {names.map((name) => {
        const bucket = groups.get(name) ?? [];
        const troponin = name === TROPONIN;
        // A serial block needs the full row for its value sequence; single
        // draws pack three-across so the list stays short.
        const serial = bucket.length >= 2;
        // The block header: test name, and for serial results the first→last
        // delta — the rise is the clinical signal, in the app's tone for
        // signed numbers (red up, blue down).
        const resulted = bucket.filter((l) => l.status === "resulted" && l.value !== null);
        const rise =
          resulted.length >= 2
            ? (resulted[resulted.length - 1].value as number) - (resulted[0].value as number)
            : null;
        return (
          <li
            key={name}
            className={`motion-safe:animate-timeline-in ${serial ? "sm:col-span-3" : ""}`}
          >
            <div className="flex items-baseline justify-between gap-2">
              <span className={troponin ? "font-semibold text-stone-900" : "text-stone-700"}>{name}</span>
              {rise !== null && (
                <span className={`shrink-0 font-mono text-xs font-semibold ${pointsTone(rise)}`}>
                  Δ {rise >= 0 ? "+" : "−"}
                  {Math.abs(rise).toFixed(1)}
                </span>
              )}
            </div>
            <div className="mt-0.5 flex flex-wrap items-end gap-x-3 gap-y-1">
              {bucket.map((lab, index) => {
                const latest = index === bucket.length - 1;
                return (
                  <span key={`${lab.collected_hours}-${index}`} className="flex items-end">
                    {index > 0 && <span className="mr-2 pb-3 text-stone-300">→</span>}
                    {lab.status === "resulted" ? (
                      <span className="text-left">
                        <span
                          className={`block font-mono ${latest ? "font-semibold text-stone-900" : "text-stone-600"}`}
                        >
                          {lab.value} <span className="text-[10px] font-normal text-stone-500">{lab.unit}</span>
                        </span>
                        <span className="block text-[10px] leading-3 text-stone-400">
                          {formatElapsedShort(lab.resulted_hours)}
                        </span>
                      </span>
                    ) : (
                      <span className="pb-2">{pending()}</span>
                    )}
                  </span>
                );
              })}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

function Vitals({ snapshot }: { snapshot: Snapshot }) {
  const { t } = useI18n();
  if (snapshot.vitals.length === 0) return <p className="text-sm text-stone-400">{t("scrubNone")}</p>;
  const latest = snapshot.vitals.length - 1;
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
      <tbody className="font-mono">
        {snapshot.vitals.map((row, index) => (
          <tr
            key={row.hours}
            // The latest row is the current patient; earlier rows dim to history.
            className={`motion-safe:animate-timeline-in ${index === latest ? "text-stone-900" : "text-stone-400"}`}
          >
            <td className="py-0.5 pr-2 font-sans">{formatElapsedShort(row.hours)}</td>
            {VITAL_ORDER.map((k) => (
              <td key={k} className={`py-0.5 pr-2 text-right ${index === latest ? "font-semibold" : ""}`}>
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
      // Past the six-hour record the snapped hour cannot follow the clock further — it stays
      // at the last grid stop — so the title says the moment lies beyond that threshold.
      label={snapshot.requested_hours > PATIENT_RECORD_HOURS
        ? t("scrubTitleBeyond")(formatElapsedTime(PATIENT_RECORD_HOURS, locale))
        : t("scrubTitle")(formatElapsedTime(snapshot.hours, locale))}
      note={scrub.pastLastCutoff ? undefined : t("scrubSubtitle")}
      className="flex-1 min-h-0"
    >
      <div className="space-y-4">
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
              <ul className="space-y-2 text-sm text-stone-700">
                {snapshot.ecgs.map((ecg) => {
                  // Chips instead of a comma-dense line: each finding reads at
                  // a glance, and an abnormal ST segment — the alarm finding —
                  // carries the red tone.
                  const findings = Object.entries(ecg.findings)
                    .filter(([, v]) => v !== "Normal" && v !== "None")
                    .map(([k, v]) => ({ key: k, value: v, alarming: k === "st_segment" }));
                  return (
                    <li key={ecg.hours} className="motion-safe:animate-timeline-in">
                      <span className="text-xs text-stone-400">{formatElapsedShort(ecg.hours)}</span>
                      {findings.length === 0 ? (
                        <span className="ml-1.5 text-stone-700">Normal</span>
                      ) : (
                        <ul className="mt-1 flex flex-wrap gap-1.5">
                          {findings.map(({ key, value, alarming }) => (
                            <li
                              key={key}
                              className={`rounded-[3px] border px-1.5 py-0.5 text-xs ${
                                alarming
                                  ? "border-red-800/30 bg-red-50 text-red-800"
                                  : "border-stone-200 bg-stone-50 text-stone-700"
                              }`}
                            >
                              {words(key)}: <span className={alarming ? "font-semibold" : ""}>{value}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  );
                })}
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
                    <span className="text-xs text-stone-400"> · {formatElapsedShort(order.hours)}</span>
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
