/**
 * Localized slug → label maps, per locale.
 *
 * The backend sends stable slugs (RiskFactor.key, Driver.feature,
 * Entry.type, imputed_fields entries). Slugs are NEVER translated at the
 * source; here they are mapped to localized display labels, with the
 * server's English label (or the raw slug) as fallback when a slug is
 * unknown to these maps (e.g. the mock adapter's own keys).
 */

import type { EntryType } from "@/lib/types";

export const LOCALES = ["en", "fr", "hi", "pa"] as const;
export type Locale = (typeof LOCALES)[number];

export function isLocale(value: unknown): value is Locale {
  return typeof value === "string" && (LOCALES as readonly string[]).includes(value);
}

/**
 * Language names are endonyms (the language's name for itself, in its own
 * script) and are never translated.
 */
export const languageNames: Record<Locale, string> = {
  en: "English",
  fr: "Français",
  hi: "हिन्दी",
  pa: "ਪੰਜਾਬੀ",
};

/** UI locale → BCP 47 tag used for date formatting. */
export const localeTags: Record<Locale, string> = {
  en: "en-CA",
  fr: "fr-CA",
  hi: "hi-IN",
  pa: "pa-IN",
};

// --- Risk factor keys (contract: the 10 tracked factors) ---------------------

export type RiskFactorKey =
  | "smoking"
  | "diabetes"
  | "hypertension"
  | "hyperlipidemia"
  | "family_history_cad"
  | "prior_mi"
  | "obesity"
  | "ckd"
  | "age_over_65"
  | "alcohol_use";

const enRiskFactorTerms: Record<RiskFactorKey, string> = {
  smoking: "Smoking",
  diabetes: "Diabetes",
  hypertension: "Hypertension",
  hyperlipidemia: "Hyperlipidemia",
  family_history_cad: "Family history of coronary artery disease",
  prior_mi: "Prior myocardial infarction",
  obesity: "Obesity",
  ckd: "Chronic kidney disease",
  age_over_65: "Age over 65",
  alcohol_use: "Alcohol use",
};

const frRiskFactorTerms: Record<RiskFactorKey, string> = {
  smoking: "Tabagisme",
  diabetes: "Diabète",
  hypertension: "Hypertension",
  hyperlipidemia: "Hyperlipidémie",
  family_history_cad: "Antécédents familiaux de coronaropathie",
  prior_mi: "Antécédent d'infarctus du myocarde",
  obesity: "Obésité",
  ckd: "Maladie rénale chronique",
  age_over_65: "Âge de plus de 65 ans",
  alcohol_use: "Consommation d'alcool",
};

const hiRiskFactorTerms: Record<RiskFactorKey, string> = {
  smoking: "धूम्रपान",
  diabetes: "मधुमेह",
  hypertension: "उच्च रक्तचाप",
  hyperlipidemia: "हाइपरलिपिडेमिया",
  family_history_cad: "पारिवारिक इतिहास में कोरोनरी धमनी रोग",
  prior_mi: "पूर्व हृदयाघात (मायोकार्डियल इन्फार्क्शन)",
  obesity: "मोटापा",
  ckd: "पुरानी गुर्दे की बीमारी",
  age_over_65: "65 वर्ष से अधिक आयु",
  alcohol_use: "शराब का सेवन",
};

const paRiskFactorTerms: Record<RiskFactorKey, string> = {
  smoking: "ਧੂਮਰਪਾਨ",
  diabetes: "ਸ਼ੂਗਰ",
  hypertension: "ਉੱਚ ਖੂਨ ਦਬਾਅ",
  hyperlipidemia: "ਹਾਈਪਰਲਿਪਿਡੈਮੀਆ",
  family_history_cad: "ਪਰਿਵਾਰਕ ਇਤਿਹਾਸ ਵਿੱਚ ਕੋਰੋਨਰੀ ਧਮਨੀ ਰੋਗ",
  prior_mi: "ਪਹਿਲਾਂ ਦਿਲ ਦਾ ਦੌਰਾ (ਮਾਇਓਕਾਰਡੀਅਲ ਇਨਫਾਰਕਟ)",
  obesity: "ਮੋਟਾਪਾ",
  ckd: "ਪੁਰਾਣੀ ਗੁਰਦੇ ਦੀ ਬਿਮਾਰੀ",
  age_over_65: "65 ਸਾਲ ਤੋਂ ਵੱਧ ਉਮਰ",
  alcohol_use: "ਸ਼ਰਾਬ ਦੀ ਵਰਤੋਂ",
};

/**
 * Lookups accept arbitrary slugs (the mock adapter and future backend keys
 * are not in the canonical set), so the public maps are widened to
 * `Record<string, string | undefined>`; `?? fallback` handles misses.
 */
export const riskFactorTerms: Record<Locale, Record<string, string | undefined>> = {
  en: enRiskFactorTerms,
  fr: frRiskFactorTerms,
  hi: hiRiskFactorTerms,
  pa: paRiskFactorTerms,
};

// --- Driver features (risk factor keys plus model inputs) ---------------------

export type DriverKey =
  | "age"
  | "sex"
  | RiskFactorKey
  | "family_history_mi"
  | "ldl_cholesterol"
  | "systolic_bp"
  | "physical_activity";

const enDriverTerms: Record<DriverKey, string> = {
  age: "Age",
  sex: "Sex",
  smoking: "Smoking",
  diabetes: "Diabetes",
  hypertension: "Hypertension",
  hyperlipidemia: "Hyperlipidemia",
  family_history_cad: "Family history of coronary artery disease",
  prior_mi: "Prior myocardial infarction",
  obesity: "Obesity",
  ckd: "Chronic kidney disease",
  age_over_65: "Age over 65",
  alcohol_use: "Alcohol use",
  family_history_mi: "Family history of early MI",
  ldl_cholesterol: "LDL cholesterol",
  systolic_bp: "Systolic blood pressure",
  physical_activity: "Physical activity",
};

const frDriverTerms: Record<DriverKey, string> = {
  age: "Âge",
  sex: "Sexe",
  smoking: "Tabagisme",
  diabetes: "Diabète",
  hypertension: "Hypertension",
  hyperlipidemia: "Hyperlipidémie",
  family_history_cad: "Antécédents familiaux de coronaropathie",
  prior_mi: "Antécédent d'infarctus du myocarde",
  obesity: "Obésité",
  ckd: "Maladie rénale chronique",
  age_over_65: "Âge de plus de 65 ans",
  alcohol_use: "Consommation d'alcool",
  family_history_mi: "Antécédents familiaux d'infarctus précoce",
  ldl_cholesterol: "Cholestérol LDL",
  systolic_bp: "Tension artérielle systolique",
  physical_activity: "Activité physique",
};

const hiDriverTerms: Record<DriverKey, string> = {
  age: "आयु",
  sex: "लिंग",
  smoking: "धूम्रपान",
  diabetes: "मधुमेह",
  hypertension: "उच्च रक्तचाप",
  hyperlipidemia: "हाइपरलिपिडेमिया",
  family_history_cad: "पारिवारिक इतिहास में कोरोनरी धमनी रोग",
  prior_mi: "पूर्व हृदयाघात (मायोकार्डियल इन्फार्क्शन)",
  obesity: "मोटापा",
  ckd: "पुरानी गुर्दे की बीमारी",
  age_over_65: "65 वर्ष से अधिक आयु",
  alcohol_use: "शराब का सेवन",
  family_history_mi: "पारिवारिक इतिहास में समयपूर्व हृदयाघात",
  ldl_cholesterol: "एलडीएल कोलेस्ट्रॉल",
  systolic_bp: "सिस्टोलिक रक्तचाप",
  physical_activity: "शारीरिक गतिविधि",
};

const paDriverTerms: Record<DriverKey, string> = {
  age: "ਉਮਰ",
  sex: "ਲਿੰਗ",
  smoking: "ਧੂਮਰਪਾਨ",
  diabetes: "ਸ਼ੂਗਰ",
  hypertension: "ਉੱਚ ਖੂਨ ਦਬਾਅ",
  hyperlipidemia: "ਹਾਈਪਰਲਿਪਿਡੈਮੀਆ",
  family_history_cad: "ਪਰਿਵਾਰਕ ਇਤਿਹਾਸ ਵਿੱਚ ਕੋਰੋਨਰੀ ਧਮਨੀ ਰੋਗ",
  prior_mi: "ਪਹਿਲਾਂ ਦਿਲ ਦਾ ਦੌਰਾ (ਮਾਇਓਕਾਰਡੀਅਲ ਇਨਫਾਰਕਟ)",
  obesity: "ਮੋਟਾਪਾ",
  ckd: "ਪੁਰਾਣੀ ਗੁਰਦੇ ਦੀ ਬਿਮਾਰੀ",
  age_over_65: "65 ਸਾਲ ਤੋਂ ਵੱਧ ਉਮਰ",
  alcohol_use: "ਸ਼ਰਾਬ ਦੀ ਵਰਤੋਂ",
  family_history_mi: "ਪਰਿਵਾਰਕ ਇਤਿਹਾਸ ਵਿੱਚ ਸਮੇਂ ਤੋਂ ਪਹਿਲਾਂ ਦਿਲ ਦਾ ਦੌਰਾ",
  ldl_cholesterol: "ਐਲ.ਡੀ.ਐਲ. ਕੋਲੈਸਟ੍ਰੋਲ",
  systolic_bp: "ਸਿਸਟੋਲਿਕ ਖੂਨ ਦਬਾਅ",
  physical_activity: "ਸਰੀਰਕ ਸਰਗਰਮੀ",
};

// Evidence-group names: the trained models explain a prediction by these groups (backend DRIVER_LABEL).
const groupTerms: Record<Locale, Record<string, string>> = {
  en: {
    "Demographics": "Demographics",
    "Presenting complaint": "Presenting complaint",
    "Medical history": "Medical history",
    "Admission reason": "Admission reason",
    "ECG": "ECG",
    "Laboratory results": "Laboratory results",
    "Troponin": "Troponin",
    "Vitals": "Vitals",
    "Imaging orders": "Imaging orders",
  },
  fr: {
    "Demographics": "Données démographiques",
    "Presenting complaint": "Plainte principale",
    "Medical history": "Antécédents médicaux",
    "Admission reason": "Motif d'admission",
    "ECG": "ECG",
    "Laboratory results": "Résultats de laboratoire",
    "Troponin": "Troponine",
    "Vitals": "Signes vitaux",
    "Imaging orders": "Examens d'imagerie",
  },
  hi: {
    "Demographics": "जनसांख्यिकी",
    "Presenting complaint": "प्रस्तुत शिकायत",
    "Medical history": "चिकित्सा इतिहास",
    "Admission reason": "भर्ती का कारण",
    "ECG": "ईसीजी",
    "Laboratory results": "प्रयोगशाला परिणाम",
    "Troponin": "ट्रोपोनिन",
    "Vitals": "महत्वपूर्ण संकेत",
    "Imaging orders": "इमेजिंग आदेश",
  },
  pa: {
    "Demographics": "ਜਨ-ਅੰਕੜੇ",
    "Presenting complaint": "ਮੌਜੂਦਾ ਸ਼ਿਕਾਇਤ",
    "Medical history": "ਮੈਡੀਕਲ ਇਤਿਹਾਸ",
    "Admission reason": "ਦਾਖ਼ਲੇ ਦਾ ਕਾਰਨ",
    "ECG": "ਈ.ਸੀ.ਜੀ.",
    "Laboratory results": "ਪ੍ਰਯੋਗਸ਼ਾਲਾ ਨਤੀਜੇ",
    "Troponin": "ਟ੍ਰੋਪੋਨਿਨ",
    "Vitals": "ਜ਼ਰੂਰੀ ਸੰਕੇਤ",
    "Imaging orders": "ਇਮੇਜਿੰਗ ਆਰਡਰ",
  },
};

export const driverTerms: Record<Locale, Record<string, string | undefined>> = {
  en: { ...enDriverTerms, ...groupTerms.en },
  fr: { ...frDriverTerms, ...groupTerms.fr },
  hi: { ...hiDriverTerms, ...groupTerms.hi },
  pa: { ...paDriverTerms, ...groupTerms.pa },
};

// --- Trained models --------------------------------------------------------------

/** Short name and one-line description of each trained model, for badges and tooltips. */
export const modelTerms: Record<Locale, Record<string, { label: string; description: string } | undefined>> = {
  en: {
    embedding: { label: "Embedding", description: "Uses all the evidence: complaint, history, ECG, labs, vitals" },
    "embedding-narrow": { label: "Narrow", description: "The same model, blind to the ECG and troponin" },
  },
  fr: {
    embedding: { label: "Embedding", description: "Utilise toutes les données : plainte, antécédents, ECG, analyses, signes vitaux" },
    "embedding-narrow": { label: "Restreint", description: "Le même modèle, aveugle à l'ECG et à la troponine" },
  },
  hi: {
    embedding: { label: "एम्बेडिंग", description: "सभी जानकारी का उपयोग करता है: शिकायत, इतिहास, ईसीजी, प्रयोगशाला, महत्वपूर्ण संकेत" },
    "embedding-narrow": { label: "सीमित", description: "वही मॉडल, ईसीजी और ट्रोपोनिन को नहीं देखता" },
  },
  pa: {
    embedding: { label: "ਐਮਬੈਡਿੰਗ", description: "ਸਾਰੀ ਜਾਣਕਾਰੀ ਵਰਤਦਾ ਹੈ: ਸ਼ਿਕਾਇਤ, ਇਤਿਹਾਸ, ਈ.ਸੀ.ਜੀ., ਪ੍ਰਯੋਗਸ਼ਾਲਾ, ਜ਼ਰੂਰੀ ਸੰਕੇਤ" },
    "embedding-narrow": { label: "ਸੀਮਤ", description: "ਉਹੀ ਮਾਡਲ, ਈ.ਸੀ.ਜੀ. ਅਤੇ ਟ੍ਰੋਪੋਨਿਨ ਨੂੰ ਨਹੀਂ ਵੇਖਦਾ" },
  },
};

// --- Entry types ---------------------------------------------------------------

const enEntryTypeTerms: Record<EntryType, string> = {
  intake: "Intake",
  visit: "Visit",
  lab: "Lab test",
  diagnostic: "Diagnostic",
  other: "Other",
};

const frEntryTypeTerms: Record<EntryType, string> = {
  intake: "Admission",
  visit: "Visite",
  lab: "Test de laboratoire",
  diagnostic: "Diagnostic",
  other: "Autre",
};

const hiEntryTypeTerms: Record<EntryType, string> = {
  intake: "भर्ती",
  visit: "विज़िट",
  lab: "प्रयोगशाला जाँच",
  diagnostic: "निदानात्मक जाँच",
  other: "अन्य",
};

const paEntryTypeTerms: Record<EntryType, string> = {
  intake: "ਦਾਖਲਾ",
  visit: "ਮੁਲਾਕਾਤ",
  lab: "ਲੈਬ ਜਾਂਚ",
  diagnostic: "ਨਿਦਾਨਕ ਜਾਂਚ",
  other: "ਹੋਰ",
};

export const entryTypeTerms: Record<Locale, Record<string, string | undefined>> = {
  en: enEntryTypeTerms,
  fr: frEntryTypeTerms,
  hi: hiEntryTypeTerms,
  pa: paEntryTypeTerms,
};
