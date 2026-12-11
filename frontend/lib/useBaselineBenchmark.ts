"use client";

/**
 * The unmasked-baseline footnote data, fetched once per page load and shared by every footnote on screen.
 * Null until it arrives, and for good if the backend has none: callers then render no footnote.
 */

import { useEffect, useState } from "react";
import { getBaselineBenchmark } from "@/lib/api";
import type { BaselineBenchmark } from "@/lib/types";

let pending: Promise<BaselineBenchmark | null> | null = null;

export function useBaselineBenchmark(): BaselineBenchmark | null {
  const [benchmark, setBenchmark] = useState<BaselineBenchmark | null>(null);
  useEffect(() => {
    let live = true;
    pending ??= getBaselineBenchmark().catch(() => null);
    void pending.then((value) => {
      if (live) setBenchmark(value);
    });
    return () => {
      live = false;
    };
  }, []);
  return benchmark;
}
