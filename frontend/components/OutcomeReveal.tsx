"use client";

/**
 * A small text button, kept at the bottom of the page, that reveals whether this patient actually had an MI. The answer
 * is fetched only when pressed (from the dataset's label files; it is never stored with the patient) and is hidden
 * again whenever another patient opens.
 */

import { useState } from "react";
import { getOutcome } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function OutcomeReveal({ caseId }: { caseId: string }) {
  const { t } = useI18n();
  const [state, setState] = useState<"hidden" | "loading" | boolean | null>("hidden");
  const reveal = () => {
    setState("loading");
    getOutcome(caseId)
      .then(setState)
      .catch(() => setState(null));
  };
  const text =
    state === "loading" ? t("outcomeLoading") : state === true ? t("outcomeHadMi") : state === false ? t("outcomeNoMi") : t("outcomeUnknown");
  return (
    <div className="pt-2 text-center">
      {state === "hidden" ? (
        <button type="button" onClick={reveal} className="text-xs text-stone-400 underline-offset-2 hover:text-stone-700 hover:underline">
          {t("outcomeReveal")}
        </button>
      ) : (
        <p className="text-xs text-stone-600" aria-live="polite">
          {text}
        </p>
      )}
    </div>
  );
}
