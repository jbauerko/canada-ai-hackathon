"use client";

import { useEffect, useState } from "react";
import { getScoreStatus } from "@/lib/api";
import type { ScoreStatus } from "@/lib/types";

export function useScoreStatus(caseId: string | null, refresh: number) {
  const [loaded, setLoaded] = useState<{ caseId: string; value: ScoreStatus } | null>(null);
  useEffect(() => {
    if (!caseId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await getScoreStatus(caseId!, controller.signal);
        if (controller.signal.aborted) return;
        setLoaded({ caseId: caseId!, value });
        if (value.status === "pending") timer = setTimeout(poll, 1500);
      } catch {
        // The chart keeps its existing score if polling is unavailable.
      }
    }
    void poll();
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [caseId, refresh]);
  return loaded?.caseId === caseId ? loaded?.value ?? null : null;
}
