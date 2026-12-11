"use client";

/**
 * The narrow model (blind to the ECG and troponin), shown only where it disagrees with the embedding model. The
 * disagreement that matters is amber and stamped "Flag": the narrow model is more concerned than the full model, so
 * something other than the ECG and troponin may be driving this patient's risk. When only the full model flags
 * (the expected case: the flag rests on the ECG and troponin) the card is a quiet note.
 */

import { useI18n } from "@/lib/i18n";
import type { Disagreement, RiskAssessment } from "@/lib/types";
import { ChartSection, Stamp } from "./chart";
import { formatPercent } from "./ui";

export function NarrowFlag({ disagreement, risk }: { disagreement: Disagreement; risk: RiskAssessment | undefined }) {
  const { t } = useI18n();
  if (disagreement.kind === "none") return null;
  const raised = disagreement.raises_flag;
  const title =
    disagreement.kind === "narrow_exceeds"
      ? t("flagExceedsTitle")
      : disagreement.kind === "narrow_only"
        ? t("flagNarrowOnlyTitle")
        : t("flagEmbeddingOnlyTitle");
  const body =
    disagreement.kind === "narrow_exceeds"
      ? t("flagExceedsBody")(String(Math.round(disagreement.delta * 100)))
      : disagreement.kind === "narrow_only"
        ? t("flagNarrowOnlyBody")
        : t("flagEmbeddingOnlyBody");
  // The narrow model's own call, and what it rests on (its three largest evidence groups).
  const confidence = risk ? (disagreement.narrow_flagged ? risk.score : 1 - risk.score) : null;
  const top = risk
    ? [...risk.drivers].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution)).slice(0, 3)
    : [];
  return (
    <div className={raised ? "rounded-md border border-amber-400 bg-amber-50/50" : ""}>
      <ChartSection
        label={title}
        action={<Stamp tone={raised ? "amber" : "ink"}>{raised ? t("flagStamp") : t("scrubModelNarrow")}</Stamp>}
      >
        <p className={`text-sm leading-relaxed ${raised ? "text-stone-800" : "text-stone-500"}`}>{body}</p>
        <div className="mt-3 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="text-xs text-stone-500">{t("scrubModelNarrow")}</span>
          <span className={`text-lg font-semibold ${disagreement.narrow_flagged ? "text-amber-800" : "text-stone-700"}`}>
            {disagreement.narrow_flagged ? t("verdictInvestigate") : t("verdictNotFlagged")}
          </span>
          {confidence !== null && (
            <span className="font-mono text-sm text-stone-500">
              {t("confidenceLabel")} {formatPercent(confidence)}
            </span>
          )}
        </div>
        {top.length > 0 && (
          <p className="mt-2 font-mono text-xs text-stone-600">
            {top.map((d) => `${d.feature} ${d.contribution >= 0 ? "+" : ""}${d.contribution.toFixed(1)}`).join(" · ")}
          </p>
        )}
      </ChartSection>
    </div>
  );
}
