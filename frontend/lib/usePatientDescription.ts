"use client";

/**
 * The generated one-sentence patient description for the summary bar: age, sex, admission reasons
 * and the presenting complaint as natural prose (GET /cases/{id}/description — Cohere on the
 * server, machine-checked and cached per inputs in the patient database). The bar keeps the
 * deterministic demographics line until the sentence lands (or forever, when the call fails).
 *
 * The result is keyed by its inputs: a stale answer is never shown for a different patient, and a
 * failed fetch resolves to an empty string so the bar settles on its fallback instead of waiting.
 */

import { useEffect, useState } from "react";
import { getPatientDescription } from "@/lib/api";
import type { PatientProfile } from "@/lib/types";
import { useI18n } from "@/lib/i18n";
import { useTranslatedText } from "@/lib/i18n/translations";

export function usePatientDescription(
  caseId: string | null,
  profile: PatientProfile | null,
  refreshToken: string,
): { text: string | null; loading: boolean } {
  const { locale } = useI18n();
  const key = JSON.stringify([caseId, refreshToken, profile?.age, profile?.sex]);
  const [description, setDescription] = useState<{ key: string; text: string } | null>(null);
  const current = description?.key === key ? description.text : null;
  const localized = useTranslatedText(current, locale);

  useEffect(() => {
    if (!caseId) return;
    const controller = new AbortController();
    void getPatientDescription(caseId, controller.signal).then(({ text }) => {
      if (!controller.signal.aborted) setDescription({ key, text: text.trim() });
    }).catch(() => {
      // The bar keeps its deterministic line when the generated description is unavailable.
      if (!controller.signal.aborted) setDescription({ key, text: "" });
    });
    return () => controller.abort();
  }, [caseId, key]);

  return {
    text: current ? localized : null,
    loading: Boolean(caseId) && current === null,
  };
}
