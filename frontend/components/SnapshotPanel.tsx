"use client";

/**
 * The patient reconstructed at the moment the time slider is on: the data known by then, each model's prediction, and
 * the predicted probability over the whole window with this moment marked. Driven by `useTimeScrub`; the data and
 * predictions come from one server snapshot, so they always describe the same instant. A lab collected but not yet
 * resulted shows as pending with no value.
 *
 * Printed-chart system (components/chart.tsx): a ChartSection document, stone
 * neutrals, and ECG red reserved for the risk marks on the trend — the model
 * lines are ink (embedding) and stone (narrow, dashed); scores are set in
 * mono, because they are data.
 */

import { BASELINE_MODEL } from "@/lib/baseline";
import type { ModelPrediction, Snapshot, SnapshotLab } from "@/lib/types";
import type { TimeScrub } from "@/lib/useTimeScrub";
import { useI18n } from "@/lib/i18n";
import { ChartSection } from "./chart";
import { formatPercent } from "./ui";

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

export function formatHour(hours: number): string {
  return String(Number(hours.toFixed(2)));
}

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
            <span className="font-mono text-stone-900">
              {lab.value} <span className="text-xs text-stone-500">{lab.unit}</span>
            </span>
          ) : (
            <span className="rounded-[3px] bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-800">
              {t("scrubPending")}
            </span>
          )}
          <span className="ml-auto text-xs text-stone-400">
            {t("scrubHour")(formatHour(lab.status === "resulted" ? lab.resulted_hours : lab.collected_hours))}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Vitals({ snapshot }: { snapshot: Snapshot }) {
  const { t } = useI18n();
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
          <tr key={row.hours}>
            <td className="py-0.5 pr-2 font-sans text-stone-400">{t("scrubHour")(formatHour(row.hours))}</td>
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

function Predictions({ snapshot }: { snapshot: Snapshot }) {
  const { t } = useI18n();
  return (
    <ul className="space-y-3">
      {MODELS.map((model) => {
        const p: ModelPrediction | undefined = snapshot.predictions.find((x) => x.model === model.id);
        if (!p) return null;
        const top = Object.entries(p.group_drivers)
          .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))
          .slice(0, 3);
        return (
          <li key={model.id} className="rounded-md border border-stone-200 p-3">
            <div className="flex items-baseline gap-3">
              <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: model.color }} />
              <span className="text-sm font-medium text-stone-700">{t(model.label)}</span>
              <span className="ml-auto font-mono text-2xl font-semibold tracking-tight" style={{ color: model.color }}>
                {formatPercent(p.probability)}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-stone-400">{t("scrubBaseline")(formatPercent(p.baseline))}</p>
            {top.length > 0 && (
              <p className="mt-1.5 text-xs text-stone-600">
                {top.map(([group, points]) => `${group} ${points >= 0 ? "+" : ""}${points.toFixed(1)}`).join(" · ")}
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

const W = 520;
const H = 150;
const PAD = { left: 34, right: 10, top: 10, bottom: 34 };

/**
 * Both models' probability, drawn only up to the slider's moment: nothing after it is shown, so the chart fills in as
 * time advances (lines, bars and the ECG/troponin markers alike). The unmasked baseline is a muted bar at each scored
 * hour behind the lines, labelled as a comparison only: it is there to show what masking buys, not as a patient score.
 * The vertical scale uses only what is visible, so its range cannot hint at what is still to come.
 */
function Trend({ scrub, snapshot }: { scrub: TimeScrub; snapshot: Snapshot }) {
  const { t } = useI18n();
  const end = scrub.cutoffs[scrub.cutoffs.length - 1] || 6;
  const here = snapshot.hours;
  const seen = (hours: number) => hours <= here + 1e-9;
  const sorted = (model: string) =>
    scrub.trajectory.filter((p) => p.model === model && seen(p.cutoff_hours)).sort((a, b) => a.cutoff_hours - b.cutoff_hours);
  const series = MODELS.map((m) => ({ ...m, points: sorted(m.id) })).filter((s) => s.points.length > 0);
  if (series.length === 0) return null;
  const baseline = sorted(BASELINE_MODEL);
  // Scale on the trained models only: the baseline can saturate at 100% and would squash the lines it is compared with.
  const top = Math.max(0.05, ...series.flatMap((s) => s.points.map((p) => p.probability))) * 1.1;
  const x = (h: number) => PAD.left + (h / end) * (W - PAD.left - PAD.right);
  const y = (p: number) => PAD.top + (1 - p / top) * (H - PAD.top - PAD.bottom);
  const events = scrub.latest;
  const ecgHours = (events?.ecgs.map((e) => e.hours) ?? []).filter(seen);
  const tropHours = (events?.labs.filter((l) => l.test_name === TROPONIN && l.status === "resulted").map((l) => l.resulted_hours) ?? []).filter(seen);
  const base = H - PAD.bottom;
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={t("scrubTrend")}>
        {[0, top / 2, top].map((v) => (
          <g key={v}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} stroke="#e7e5e4" strokeWidth="1" />
            <text x={PAD.left - 4} y={y(v) + 3} textAnchor="end" fontSize="9" fill="#a8a29e">
              {formatPercent(v)}
            </text>
          </g>
        ))}
        {Array.from({ length: Math.floor(end) + 1 }, (_, h) => (
          <text key={h} x={x(h)} y={H - 4} textAnchor="middle" fontSize="9" fill="#a8a29e">
            {h}h
          </text>
        ))}
        {baseline.map((p) => {
          const shown = Math.min(p.probability, top); // clipped at the top of the chart; the hover text has the value
          return (
            <rect key={p.cutoff_hours} x={x(p.cutoff_hours) - 5} y={y(shown)} width="10" height={base - y(shown)} fill="#cbd5e1" opacity="0.75">
              <title>{`${t("scrubLegendBaseline")}: ${formatPercent(p.probability)}`}</title>
            </rect>
          );
        })}
        {series.map((s) => (
          <polyline
            key={s.id}
            fill="none"
            stroke={s.color}
            strokeWidth="2"
            strokeDasharray={s.dash}
            strokeLinejoin="round"
            points={s.points.map((p) => `${x(p.cutoff_hours)},${y(p.probability)}`).join(" ")}
          />
        ))}
        {/* ECG and troponin results are risk marks: ECG red, distinct shapes. */}
        {ecgHours.map((h, i) => (
          <circle key={`e${i}`} cx={x(h)} cy={base + 9} r="3" fill="#b91c1c" />
        ))}
        {tropHours.map((h, i) => (
          <rect key={`t${i}`} x={x(h) - 3} y={base + 14} width="6" height="6" fill="#b91c1c" />
        ))}
        <line x1={x(here)} x2={x(here)} y1={PAD.top} y2={base} stroke="#1c1917" strokeWidth="1.5" />
        {series.map((s) => {
          const p = s.points.find((q) => Math.abs(q.cutoff_hours - here) < 1e-6);
          return p ? <circle key={s.id} cx={x(here)} cy={y(p.probability)} r="4" fill={s.color} stroke="white" strokeWidth="1.5" /> : null;
        })}
      </svg>
      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-stone-500">
        <span>{t("scrubTrend")}</span>
        {baseline.length > 0 && (
          <span className="inline-flex items-center gap-1">
            <svg width="8" height="8" aria-hidden="true">
              <rect x="0" y="0" width="8" height="8" fill="#cbd5e1" />
            </svg>
            {t("scrubLegendBaseline")}
          </span>
        )}
        <span className="inline-flex items-center gap-1">
          <svg width="8" height="8" aria-hidden="true">
            <circle cx="4" cy="4" r="3" fill="#b91c1c" />
          </svg>
          {t("scrubLegendEcg")}
        </span>
        <span className="inline-flex items-center gap-1">
          <svg width="8" height="8" aria-hidden="true">
            <rect x="1" y="1" width="6" height="6" fill="#b91c1c" />
          </svg>
          {t("scrubLegendTroponin")}
        </span>
      </div>
    </div>
  );
}

export function SnapshotPanel({ scrub }: { scrub: TimeScrub }) {
  const { t } = useI18n();
  const snapshot = scrub.snapshot;
  if (!scrub.available || !snapshot) return null;
  return (
    <ChartSection
      label={t("scrubTitle")(formatHour(snapshot.hours))}
      note={t("scrubSubtitle")}
      action={scrub.loading ? <span className="text-xs text-stone-400">{t("scrubLoading")}</span> : undefined}
    >
      {scrub.failed && <p className="mb-3 rounded-[4px] bg-red-50 px-3 py-2 text-sm text-red-700">{t("scrubError")}</p>}
      <div className={`grid gap-6 lg:grid-cols-2 ${scrub.loading ? "opacity-70" : ""}`}>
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
                      <span className="text-xs text-stone-400">{t("scrubHour")(formatHour(ecg.hours))} · </span>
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
                      <span className="text-xs text-stone-400"> · {t("scrubHour")(formatHour(order.hours))}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Block>
          </div>
        </div>
        <div className="space-y-4">
          <Block title={t("scrubPredictions")}>
            <Predictions snapshot={snapshot} />
          </Block>
          <Trend scrub={scrub} snapshot={snapshot} />
        </div>
      </div>
    </ChartSection>
  );
}
