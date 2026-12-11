"use client";

import { useEffect, useRef, useState } from "react";

type ContextResult<T> =
  | { status: "loading" | "failed" }
  | { status: "loaded"; value: T };

export function useRequestedContext<T>(key: string) {
  const [result, setResult] = useState<{ key: string; outcome: ContextResult<T> } | null>(null);
  const active = useRef<{ key: string; controller: AbortController } | null>(null);

  useEffect(() => () => {
    if (active.current?.key === key) {
      active.current.controller.abort();
      active.current = null;
    }
  }, [key]);

  async function load(request: (signal: AbortSignal) => Promise<T>) {
    active.current?.controller.abort();
    const controller = new AbortController();
    active.current = { key, controller };
    setResult({ key, outcome: { status: "loading" } });
    try {
      const value = await request(controller.signal);
      if (!controller.signal.aborted) setResult({ key, outcome: { status: "loaded", value } });
    } catch {
      if (!controller.signal.aborted) setResult({ key, outcome: { status: "failed" } });
    } finally {
      if (active.current?.controller === controller) active.current = null;
    }
  }

  return { outcome: result?.key === key ? result.outcome : null, load };
}
