"use client";

/**
 * Footnote under a model comparison: how the same kind of model trained WITHOUT masking compares at the hour on screen.
 * It shows one percentage per model (the share of MIs found in each one's top 10% of patients) and nothing else: the
 * baseline's per-patient predictions are never stored. The sentence says which side finds more, so it reads the same
 * whether the trained model wins (arrival, before results exist) or the two are level (later in the window).
 */

import { useI18n } from "@/lib/i18n";
import { useBaselineBenchmark } from "@/lib/useBaselineBenchmark";

export function BaselineFootnote({ hours }: { hours: number }) {
  const { t } = useI18n();
  const benchmark = useBaselineBenchmark();
  if (!benchmark || benchmark.by_cutoff.length === 0) return null;
  // The benchmark is on the scored cutoff grid; show the latest stop at or before the hour on screen.
  const stops = [...benchmark.by_cutoff].sort((a, b) => a.hours - b.hours);
  const at = [...stops].reverse().find((stop) => stop.hours <= hours + 1e-9) ?? stops[0];
  const baseline = at.found[benchmark.baseline];
  const ours = at.found["embedding"];
  if (baseline === undefined || ours === undefined) return null;
  return (
    <p className="mt-3 text-xs leading-relaxed text-slate-400" title={t("baselineFootnoteTitle")}>
      † {t("baselineFootnote")(String(Number(at.hours.toFixed(2))), baseline, ours)}
    </p>
  );
}
