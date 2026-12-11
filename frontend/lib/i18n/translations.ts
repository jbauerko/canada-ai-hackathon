"use client";

/**
 * Clinical-content translation flow (POST /translate, Cohere-backed).
 *
 * Canonical data stays English — translation is presentation-only. When the
 * active locale isn't English, entry contents and risk-factor values are
 * translated in ONE batched request per case/locale change, cached here as
 * (locale, source text) → translated text, and swapped in when they arrive.
 * Canonical English renders until then (no spinners, no layout shift); on
 * failure the canonical text stays and the error is logged. Verbatim
 * evidence quotes are NEVER translated.
 *
 * The cache is module-level state read through useSyncExternalStore (the
 * docs-recommended pattern for browser-mutable stores): the hook re-renders
 * when a batch lands, without setState-in-effect.
 */

import { useEffect, useSyncExternalStore } from "react";
import { translateTexts } from "@/lib/api";
import type { PatientCase } from "@/lib/types";
import type { Locale } from "./terms";

/** The /translate contract accepts 1..50 texts per request. */
const MAX_BATCH = 50;

/** (locale, source text) → translated text. Survives case refreshes and
 *  locale switches, so going back to a locale never re-fetches. */
const cache = new Map<string, string>();

/** (locale, source text) keys currently in an in-flight request (dedupes
 *  React strict-mode double effects and rapid re-runs). */
const pending = new Set<string>();

/** Bumped whenever the cache changes; the useSyncExternalStore snapshot. */
let cacheVersion = 0;

const cacheListeners = new Set<() => void>();

function subscribeCache(listener: () => void): () => void {
  cacheListeners.add(listener);
  return () => cacheListeners.delete(listener);
}

function getCacheVersion(): number {
  return cacheVersion;
}

function getServerCacheVersion(): number {
  return 0;
}

function cacheKey(locale: Locale, text: string): string {
  return `${locale}::${text}`;
}

function storeTranslations(locale: Locale, texts: string[], translations: string[]): void {
  texts.forEach((text, index) => {
    const translated = translations[index];
    if (typeof translated === "string" && translated.length > 0) {
      cache.set(cacheKey(locale, text), translated);
    }
  });
  cacheVersion += 1;
  for (const listener of cacheListeners) listener();
}

/** The translatable clinical texts of a case: entry contents plus non-null
 *  risk-factor values. Quotes and titles are excluded (never translated). */
function collectTexts(patientCase: PatientCase): string[] {
  const texts = new Set<string>();
  for (const entry of patientCase.entries) {
    if (entry.content.trim().length > 0) texts.add(entry.content);
  }
  for (const factor of patientCase.risk_factors) {
    if (factor.value !== null && factor.value.trim().length > 0) texts.add(factor.value);
  }
  return [...texts];
}

/**
 * Returns a source-text → translated-text map for the case's clinical texts
 * in the active locale (empty for English, whose canonical text is final).
 * Fetches missing texts in one batched /translate call per case/locale.
 */
export function useTranslations(
  patientCase: PatientCase | null,
  locale: Locale,
): Record<string, string> {
  useSyncExternalStore(subscribeCache, getCacheVersion, getServerCacheVersion);

  useEffect(() => {
    if (!patientCase || locale === "en") return;
    const missing = collectTexts(patientCase).filter((text) => {
      const key = cacheKey(locale, text);
      if (cache.has(key) || pending.has(key)) return false;
      pending.add(key);
      return true;
    });
    if (missing.length === 0) return;

    void (async () => {
      try {
        // One batch per contract limit; the usual case is a single call.
        for (let start = 0; start < missing.length; start += MAX_BATCH) {
          const batch = missing.slice(start, start + MAX_BATCH);
          const result = await translateTexts(batch, locale);
          storeTranslations(locale, batch, result.translations);
        }
      } catch (err) {
        // Presentation-only: keep canonical text, log quietly.
        console.warn("Translation failed; showing canonical text", err);
      } finally {
        for (const text of missing) pending.delete(cacheKey(locale, text));
      }
    })();
  }, [patientCase, locale]);

  // Derived view of the cache for this case + locale (pure read).
  const translated: Record<string, string> = {};
  if (patientCase && locale !== "en") {
    for (const text of collectTexts(patientCase)) {
      const hit = cache.get(cacheKey(locale, text));
      if (hit !== undefined) translated[text] = hit;
    }
  }
  return translated;
}

/**
 * Translates ONE canonical English text for display (e.g. the guidance
 * narrative). English — or a null text — returns unchanged ("" for null).
 * Non-English locales reuse the shared cache: a miss fetches via one
 * /translate call (deduped against in-flight batches), while the canonical
 * text renders until the swap lands (no spinners, no layout shift).
 * Citation markers like [1] ride along inside the translated text.
 */
export function useTranslatedText(text: string | null, locale: Locale): string {
  useSyncExternalStore(subscribeCache, getCacheVersion, getServerCacheVersion);

  useEffect(() => {
    if (text === null || locale === "en") return;
    const key = cacheKey(locale, text);
    if (cache.has(key) || pending.has(key)) return;
    pending.add(key);
    void (async () => {
      try {
        const result = await translateTexts([text], locale);
        storeTranslations(locale, [text], result.translations);
      } catch (err) {
        // Presentation-only: keep canonical text, log quietly.
        console.warn("Translation failed; showing canonical text", err);
      } finally {
        pending.delete(key);
      }
    })();
  }, [text, locale]);

  if (text === null || locale === "en") return text ?? "";
  return cache.get(cacheKey(locale, text)) ?? text;
}
