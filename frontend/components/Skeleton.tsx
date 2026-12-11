"use client";

/**
 * Skeletons for cards whose data is loading or updating: grey bars in the card's own shape, so the layout holds still
 * and nobody reads a stale number as current. They share the blank board's stone palette and pulse unless the
 * viewer prefers reduced motion. Each one announces itself to screen readers as loading.
 *
 * useSettledBusy delays the switch to a skeleton by a beat, so a refresh that answers almost at once (a step of clock
 * playback) never flashes grey.
 */

import { useEffect, useState } from "react";
import { useI18n } from "@/lib/i18n";

const SETTLE_MS = 180;

/** True once `busy` has stayed on for a moment; false as soon as it turns off. */
export function useSettledBusy(busy: boolean, delay = SETTLE_MS): boolean {
  const [late, setLate] = useState(false);
  useEffect(() => {
    if (!busy) return;
    const timer = setTimeout(() => setLate(true), delay);
    return () => {
      clearTimeout(timer);
      setLate(false);
    };
  }, [busy, delay]);
  return busy && late;
}

/**
 * For a form section whose boxes a model is filling (a parsed note, sheet, dictation or photo): every input, box
 * and menu inside turns into a pulsing grey bar in place, so the form keeps its layout and nobody types into a box
 * that is about to be overwritten. Put it on the section's className together with aria-busy.
 */
export const FILLING_FIELDS = [
  "[&_:is(input,textarea,select)]:border-transparent",
  "[&_:is(input,textarea,select)]:bg-stone-200/80",
  "[&_:is(input,textarea,select)]:text-transparent",
  "[&_:is(input,textarea)::placeholder]:text-transparent",
  "[&_:is(input,textarea,select)]:motion-safe:animate-pulse",
].join(" ");

export function Bone({ className = "" }: { className?: string }) {
  return <div aria-hidden="true" className={`rounded-sm bg-stone-200/80 motion-safe:animate-pulse ${className}`} />;
}

const WIDTHS = ["w-11/12", "w-4/5", "w-2/3", "w-3/4", "w-1/2", "w-5/6"];

/** A paragraph's worth of lines, for the body of a card that keeps its own header. */
export function SkeletonText({ lines = 3, className = "" }: { lines?: number; className?: string }) {
  const { t } = useI18n();
  return (
    <div role="status" aria-busy="true" className={`space-y-2.5 ${className}`}>
      <span className="sr-only">{t("skeletonLoading")}</span>
      {Array.from({ length: lines }, (_, index) => (
        <Bone key={index} className={`h-3 ${WIDTHS[index % WIDTHS.length]}`} />
      ))}
    </div>
  );
}

/** A whole card: a title bar and text lines in the chart's card frame. */
export function SkeletonCard({ lines = 4, className = "" }: { lines?: number; className?: string }) {
  return (
    <section className={`rounded-md border border-stone-200 bg-white p-5 ${className}`}>
      <Bone className="mb-4 h-2.5 w-28" />
      <SkeletonText lines={lines} />
    </section>
  );
}

/** The risk panel's shape: verdict and score, the bar, then the drivers in two columns. */
export function RiskSkeleton() {
  const { t } = useI18n();
  return (
    <section role="status" aria-busy="true" className="rounded-md border border-stone-200 bg-white p-5">
      <span className="sr-only">{t("skeletonLoading")}</span>
      <div className="flex items-baseline justify-between gap-6">
        <Bone className="h-7 w-40" />
        <Bone className="h-7 w-16" />
      </div>
      <Bone className="mt-3 h-1.5 w-full" />
      <Bone className="mt-6 h-2.5 w-20" />
      <div className="mt-3 grid gap-x-8 gap-y-4 sm:grid-cols-2">
        {[0, 1, 2, 3].map((cell) => (
          <div key={cell} className="space-y-2">
            <div className="flex justify-between gap-4">
              <Bone className="h-3 w-1/2" />
              <Bone className="h-3 w-12" />
            </div>
            <Bone className="h-3 w-5/6" />
          </div>
        ))}
      </div>
    </section>
  );
}

/** Placeholder rows for a list that is still loading (the sidebar's patients). */
export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  const { t } = useI18n();
  return (
    <div role="status" aria-busy="true">
      <span className="sr-only">{t("skeletonLoading")}</span>
      <ul className="space-y-1">
      {Array.from({ length: rows }, (_, index) => (
        <li key={index} className="flex items-center gap-3 rounded-md px-3 py-2.5">
          <Bone className="size-8 shrink-0 rounded-full" />
          <div className="flex-1 space-y-1.5">
            <Bone className="h-3 w-2/3" />
            <Bone className="h-2.5 w-1/3" />
          </div>
          <Bone className="h-4 w-8" />
        </li>
      ))}
      </ul>
    </div>
  );
}
