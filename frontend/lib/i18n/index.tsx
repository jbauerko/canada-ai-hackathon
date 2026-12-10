"use client";

/**
 * Locale context for the client-side UI.
 *
 * The app is fully client-rendered, so — per the Next.js docs on sharing
 * locale without i18n routing — the locale lives in a React context provided
 * by a Client Component (LocaleProvider) mounted in the root layout, and
 * every component reads it via useI18n().
 *
 * The locale is external browser state (localStorage / navigator.languages),
 * read through useSyncExternalStore with a server snapshot of "en": the
 * prerendered HTML always renders English, hydration starts from English,
 * and React switches to the persisted locale right after hydration without
 * any hydration mismatch (the pattern recommended by the Next.js docs for
 * browser-only values).
 */

import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { en, type Dictionary, type DictionaryKey } from "./en";
import { fr } from "./fr";
import { hi } from "./hi";
import { pa } from "./pa";
import { isLocale, type Locale } from "./terms";

export { LOCALES, isLocale, languageNames, localeTags } from "./terms";
export type { Locale } from "./terms";
export type { Dictionary, DictionaryKey } from "./en";

const DICTIONARIES: Record<Locale, Dictionary> = { en, fr, hi, pa };

/** Dictionary lookup: `t("riskTitle")` for plain strings, or call the
 *  result for templates, e.g. `t("ageYears")(67)`. Missing keys fall back
 *  to English (compile-enforced completeness makes this a safety net). */
export type Translator = <K extends DictionaryKey>(key: K) => Dictionary[K];

function createTranslator(locale: Locale): Translator {
  return <K extends DictionaryKey>(key: K): Dictionary[K] =>
    DICTIONARIES[locale][key] ?? en[key];
}

// --- Locale store (module-level external store) ------------------------------

const STORAGE_KEY = "locale";
const listeners = new Set<() => void>();

/** In-session override set by the switcher; wins over stored/derived locale
 *  so a switch takes effect even when localStorage is unavailable. */
let overrideLocale: Locale | null = null;

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Browser locale resolution: explicit choice → localStorage → navigator.languages → "en". */
function getSnapshot(): Locale {
  if (overrideLocale !== null) return overrideLocale;
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (isLocale(stored)) return stored;
  } catch {
    // localStorage unavailable (private mode etc.) — fall through.
  }
  const languages =
    typeof navigator !== "undefined" && navigator.languages
      ? navigator.languages
      : typeof navigator !== "undefined" && navigator.language
        ? [navigator.language]
        : [];
  for (const candidate of languages) {
    const base = candidate.toLowerCase().split("-")[0]; // "fr-CA" → "fr"
    if (isLocale(base)) return base;
  }
  return "en";
}

function getServerSnapshot(): Locale {
  return "en";
}

function setLocale(next: Locale): void {
  overrideLocale = next;
  try {
    window.localStorage.setItem(STORAGE_KEY, next);
  } catch {
    // Persisting is best-effort; the override keeps the session consistent.
  }
  for (const listener of listeners) listener();
}

// --- Context ------------------------------------------------------------------

interface I18nContextValue {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  t: Translator;
}

const I18nContext = createContext<I18nContextValue | null>(null);

export function LocaleProvider({ children }: { children: ReactNode }) {
  const locale = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);

  // Keep <html lang> in step with the active locale (post-hydration DOM sync).
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const t = useMemo(() => createTranslator(locale), [locale]);
  const value = useMemo<I18nContextValue>(() => ({ locale, setLocale, t }), [locale, t]);

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nContextValue {
  const context = useContext(I18nContext);
  if (!context) throw new Error("useI18n must be used within a LocaleProvider");
  return context;
}
