"use client";

/** Optional guideline context with verbatim source excerpts. */

import { useRequestedContext } from "@/lib/useRequestedContext";
import { getGuidance } from "@/lib/api";
import type { Guidance } from "@/lib/types";
import { riskFactorTerms } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";
import { useTranslatedText } from "@/lib/i18n/translations";
import { ChartSection, Stamp } from "./chart";

/**
 * Narrative with [n] citation markers rendered as superscript references.
 * Splitting on /\[(\d+)\]/ turns "claim [1] claim [2]" into alternating
 * text / digit-group parts; a translation that drops the markers yields
 * plain text parts only, which still render.
 */
function Narrative({ text }: { text: string }) {
  const parts = text.split(/\[(\d+)\]/);
  return (
    <p className="text-sm leading-relaxed text-stone-700">
      {parts.map((part, index) =>
        index % 2 === 1 ? (
          <sup key={index} className="ml-0.5 font-semibold text-stone-800">
            {part}
          </sup>
        ) : (
          part
        ),
      )}
    </p>
  );
}

export function GuidancePanel({ caseId, refreshToken, onLoaded }: {
  caseId: string;
  refreshToken: string;
  onLoaded?: (guidance: Guidance) => void;
}) {
  const { locale, t } = useI18n();
  const { outcome, load } = useRequestedContext<Guidance>(JSON.stringify([caseId, refreshToken]));
  const guidance = outcome?.status === "loaded" ? outcome.value : null;
  const narrative = useTranslatedText(guidance?.narrative ?? null, locale);

  const isMockModel = guidance?.model === "mock";
  const modelBadge = guidance ? (
    <Stamp
      tone={isMockModel ? "amber" : "ink"}
      title={t("guidanceModelTitle")(guidance.model)}
    >
      {isMockModel ? t("mockModelBadge") : guidance.model}
    </Stamp>
  ) : undefined;

  const empty =
    guidance !== null &&
    (guidance.narrative.trim().length === 0 || guidance.citations.length === 0);

  const terms = riskFactorTerms[locale];

  return (
    <ChartSection
      label={t("guidanceTitle")}
      note={t("guidanceSubtitle")}
      action={modelBadge}
      className="flex-1 min-h-0"
    >
      {outcome?.status === "loading" ? (
        <p role="status" className="text-sm text-stone-500">{t("guidanceLoading")}</p>
      ) : empty ? (
        <p className="text-sm text-stone-400">{t("guidanceEmpty")}</p>
      ) : guidance ? (
        <div>
          <Narrative text={narrative} />
          <div className="mt-6">
            <h3 className="text-sm font-semibold text-stone-900">{t("guidanceCitations")}</h3>
            <ul className="mt-3 space-y-4">
              {guidance.citations.map((citation, index) => {
                // citations[i] backs marker [i+1]; show the number for reference.
                const factorLabel =
                  citation.factor_key === null
                    ? null
                    : terms[citation.factor_key] ?? citation.factor_key;
                return (
                  <li key={`${index}-${citation.source}`}>
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-xs">
                      <span className="font-semibold text-stone-800">[{index + 1}]</span>
                      {factorLabel && (
                        <span className="font-medium text-stone-700">{factorLabel}</span>
                      )}
                      <span className="font-mono text-[11px] text-stone-400">
                        {citation.url ? (
                          <a
                            href={citation.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="underline decoration-stone-300 underline-offset-2 hover:text-stone-900"
                          >
                            {citation.source}
                          </a>
                        ) : (
                          citation.source
                        )}{" "}
                        · {citation.section}
                      </span>
                    </div>
                    <blockquote className="mt-1.5 border-l-2 border-blue-800 pl-3 text-sm italic text-stone-600">
                      &ldquo;{citation.quote}&rdquo;
                    </blockquote>
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      ) : (
        <>
          {outcome?.status === "failed" && <p role="status" className="mb-2 text-sm text-stone-500">{t("guidanceError")}</p>}
          <button
            type="button"
            onClick={() => void load(async (signal) => {
              const result = await getGuidance(caseId, signal);
              if (!signal.aborted) onLoaded?.(result);
              return result;
            })}
            className="rounded border border-stone-300 px-3 py-1.5 text-sm font-medium text-stone-700 transition-colors hover:bg-stone-100"
          >
            {t("guidanceLoad")}
          </button>
        </>
      )}
    </ChartSection>
  );
}
