/**
 * TypeScript types mirroring docs/api-contract.md exactly.
 * Do not deviate from the contract: the FastAPI backend and this
 * frontend must agree on these shapes.
 */

export type Sex = "male" | "female" | null;

export interface PatientProfile {
  name: string | null;
  age: number | null;
  sex: Sex;
}

export interface RiskFactor {
  key: string; // stable slug, e.g. "smoking"
  label: string; // display label, e.g. "Current smoker"
  present: boolean; // true = factor found in patient info
  value: string | null; // e.g. "20 pack-years"
  quote: string | null; // verbatim evidence from the note (provenance)
  updated_at: string; // ISO timestamp
}

export type EntryType = "intake" | "visit" | "lab" | "diagnostic";

export interface Entry {
  entry_id: string;
  type: EntryType;
  title: string; // e.g. "Initial intake", "Cardiology follow-up"
  content: string; // the original note text
  created_at: string; // ISO timestamp
  language?: string | null; // ISO-639-1 code of the note's detected language, null/omitted when unknown
}

export interface Driver {
  feature: string; // e.g. "age", "smoking"
  contribution: number; // signed contribution, in RiskAssessment.driver_unit
  value: number | boolean | null;
}

export interface RiskAssessment {
  score: number; // 0..1 predicted acute-MI probability
  ci_lower: number | null; // 0..1; null when the model gives a point estimate only
  ci_upper: number | null; // 0..1
  drivers: Driver[]; // sorted by |contribution| desc
  driver_unit?: "log_odds" | "probability_points"; // contribution unit; omitted means log_odds
  imputed_fields: string[]; // unknown inputs that widened the CI
  model: string; // "mock" until real artifact lands
  assessed_at: string; // ISO timestamp
}

/** One model's precomputed risk at one cutoff hour (contract: GET /cases/{id}/predictions). */
export interface ModelPrediction {
  model: string;
  cutoff_hours: number;
  probability: number;
  baseline: number; // the model's score with no evidence at that cutoff
  group_drivers: Record<string, number>; // evidence group -> signed percentage points
  top_features: [string, number][];
  artifact_sha256: string;
  computed_at: string;
}

export interface PatientCase {
  case_id: string;
  profile: PatientProfile;
  risk_factors: RiskFactor[]; // all tracked factors; highlighted = present
  entries: Entry[]; // oldest first (timeline grows)
  risk: RiskAssessment | null; // null until first assessment
}

// ---- Patient picker (contract: GET /patients) ----

export interface PatientSummary {
  case_id: string; // open it with GET /cases/{case_id}
  name: string | null;
  age: number | null;
  sex: Sex;
  source: string; // "app" for patients created in the UI; otherwise the imported dataset's name
  source_ref: string | null; // the dataset's own id for an imported patient
  hospital_num: number | null;
  summary: string | null; // admission reason, or the start of the intake note
  risk_score: number | null; // latest assessment, null until one exists
  risk_model: string | null;
  created_at: string; // ISO timestamp
  updated_at: string; // ISO timestamp
}

export interface PatientList {
  items: PatientSummary[];
  total: number; // matches for the query, across all pages
  limit: number;
  offset: number;
}

// ---- Endpoint-specific responses (contract: POST /transcribe) ----

export interface TranscribeResponse {
  text: string; // transcript of the submitted audio
}

// ---- Endpoint-specific responses (contract: POST /vision) ----

export interface VisionResponse {
  text: string; // faithful transcription of the text visible in the submitted image
}

// ---- Endpoint-specific responses (contract: POST /translate) ----

export interface TranslateResponse {
  translations: string[]; // translations[i] corresponds to texts[i]
  model: string; // Cohere translate model id; "identity" for target "en"
}

// ---- Endpoint-specific responses (contract: GET /cases/{id}/guidance) ----

export interface Citation {
  factor_key: string | null; // tracked factor key this passage speaks to, or null for general context
  quote: string; // verbatim excerpt of a retrieved guideline chunk (machine-validated)
  source: string; // corpus file name, e.g. "ccs-secondary-prevention-pathway.md"
  section: string; // guideline section heading, or "page N"
  url: string | null; // corpus source URL when the document declares one
}

export interface Guidance {
  narrative: string; // guideline context for the clinician; claims carry markers [1]..[n]
  citations: Citation[]; // citations[i] backs marker [i+1]; quotes verbatim, machine-validated
  model: string; // Cohere chat model id, or "mock" from the frontend mock adapter
}

// ---- Request bodies (contract: POST /cases, POST /cases/{id}/entries) ----

export interface CreateCaseRequest {
  name?: string;
  age?: number;
  sex?: Sex;
  intake_note: string;
}

// ---- Structured intake parsing (contract: POST /intake-parse) ---------------

/** Free-text admission note → structured fields + the leftover free text. */
export interface IntakeParseResult {
  name: string | null;
  age: number | null;
  sex: "male" | "female" | null;
  reason: string | null;
  presenting_illness: string | null;
  medical_history: string[];
  medications: string[];
  allergies: string | null;
  social_history: string | null;
  family_history: string | null;
  remaining_text: string;
}

/** Vital signs extracted from a follow-up note; null when absent. */
export interface EntryVitals {
  blood_pressure: string | null;
  heart_rate: string | null;
  respiratory_rate: string | null;
  temperature: string | null;
  spo2: string | null;
}

/** Follow-up note (visit/lab/diagnostic) → history sections + measurements. */
export interface EntryParseResult {
  reason: string | null;
  presenting_illness: string | null;
  medical_history: string[];
  medications: string[];
  allergies: string | null;
  social_history: string | null;
  family_history: string | null;
  vitals: EntryVitals;
  lab_results: string[];
  ecg_findings: string | null;
  remaining_text: string;
}

export type AddEntryType = Exclude<EntryType, "intake">;

export interface AddEntryRequest {
  type: AddEntryType;
  title: string;
  content: string;
}
