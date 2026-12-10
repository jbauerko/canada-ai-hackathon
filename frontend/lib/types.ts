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
  contribution: number; // signed log-odds contribution
  value: number | boolean | null;
}

export interface RiskAssessment {
  score: number; // 0..1 predicted acute-MI probability
  ci_lower: number; // 0..1
  ci_upper: number; // 0..1
  drivers: Driver[]; // sorted by |contribution| desc
  imputed_fields: string[]; // unknown inputs that widened the CI
  model: string; // "mock" until real artifact lands
  assessed_at: string; // ISO timestamp
}

export interface PatientCase {
  case_id: string;
  profile: PatientProfile;
  risk_factors: RiskFactor[]; // all tracked factors; highlighted = present
  entries: Entry[]; // oldest first (timeline grows)
  risk: RiskAssessment | null; // null until first assessment
}

// ---- Endpoint-specific responses (contract: POST /transcribe) ----

export interface TranscribeResponse {
  text: string; // transcript of the submitted audio
}

// ---- Endpoint-specific responses (contract: POST /translate) ----

export interface TranslateResponse {
  translations: string[]; // translations[i] corresponds to texts[i]
  model: string; // Cohere translate model id; "identity" for target "en"
}

// ---- Request bodies (contract: POST /cases, POST /cases/{id}/entries) ----

export interface CreateCaseRequest {
  name?: string;
  age?: number;
  sex?: Sex;
  intake_note: string;
}

export type AddEntryType = Exclude<EntryType, "intake">;

export interface AddEntryRequest {
  type: AddEntryType;
  title: string;
  content: string;
}
