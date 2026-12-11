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

export type EntryType = "intake" | "visit" | "lab" | "diagnostic" | "other";

export interface Entry {
  entry_id: string;
  type: EntryType;
  title: string; // e.g. "Initial intake", "Cardiology follow-up"
  content: string; // the original note text
  created_at: string; // ISO timestamp
  recorded_at?: string | null; // separate clinical assessment timestamp, if present
  language?: string | null; // ISO-639-1 code of the note's detected language, null/omitted when unknown
}

export interface Driver {
  feature: string; // e.g. "age", "smoking"
  contribution: number; // signed contribution, in RiskAssessment.driver_unit
  value: number | boolean | null;
}

/** One Cohere annotation: what is abnormal about a driver's findings at this moment. */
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

// ---- Time scrubbing (contract: GET /cases/{id}/snapshot) ----

export interface SnapshotVitals {
  hours: number;
  values: Record<string, number>; // hr, sbp, dbp, respiratory_rate, temperature
}

export interface SnapshotLab {
  test_name: string;
  unit: string;
  collected_hours: number;
  resulted_hours: number;
  status: "resulted" | "pending";
  value: number | null; // null while pending: a result is never shown before it is available
}

export interface SnapshotEcg {
  hours: number;
  findings: Record<string, string>; // only the fields the tracing states
}

export interface SnapshotImaging {
  order_id: string;
  modality: string;
  hours: number;
}

/** The patient as they stood `hours` after presentation, with each model's prediction at that moment. */
export interface Snapshot {
  case_id: string;
  hours: number; // the requested time snapped down to the prediction grid; data and predictions both use it
  requested_hours: number;
  cutoffs: number[]; // the grid the patient has predictions for, ascending (the slider's stops)
  presentation_time: string;
  as_of_time: string;
  complaint: string | null;
  admission_reasons: string[];
  comorbidities: string[];
  vitals: SnapshotVitals[];
  labs: SnapshotLab[];
  ecgs: SnapshotEcg[];
  imaging: SnapshotImaging[];
  predictions: ModelPrediction[];
  driver_values?: Record<string, string>; // recorded evidence by model evidence group
  driver_sources?: Record<string, string>; // provenance for driver_values: the recorded resource behind each group's value (hover)
  decision?: Decision | null; // the embedding model's call at `hours`
  narrow_decision?: Decision | null;
  disagreement?: Disagreement | null; // narrow vs embedding at `hours`
}

// ---- Binary calls and the narrow-vs-embedding flag (contract: Decision, Disagreement, ModelFlags) ----

/** A model's call as a binary with a confidence: the chance the call is right (the probability when flagged). */
export interface Decision {
  flagged: boolean; // worth investigating
  confidence: number; // 0..1
  probability: number;
  threshold: number; // flagged at or above this (backend INVESTIGATE_THRESHOLD)
}

export type FlagKind = "none" | "narrow_exceeds" | "narrow_only" | "embedding_only";

/** The narrow model (no ECG, no troponin) against the embedding model at one moment. */
export interface Disagreement {
  kind: FlagKind;
  embedding_flagged: boolean;
  narrow_flagged: boolean;
  delta: number; // narrow probability minus embedding probability
  narrow_exceeds: boolean; // higher by at least the margin: something besides the ECG and troponin may be driving risk
  raises_flag: boolean; // narrow_exceeds or narrow_only
  threshold: number;
  margin: number; // backend DISAGREEMENT_MARGIN
}

/** A flag as cached in the database for one cutoff hour. */
export interface ModelFlags extends Disagreement {
  cutoff_hours: number;
  embedding_probability: number;
  narrow_probability: number;
  computed_at: string;
  stale: boolean; // cached under thresholds that differ from the current configuration
}

export interface PatientCase {
  case_id: string;
  entered_at?: string | null; // recorded presentation or chart creation time
  presenting_complaint?: string | null;
  profile: PatientProfile;
  measurements?: { weight_kg: number | null; height_cm: number | null }; // from the latest triage assessment
  risk_factors: RiskFactor[]; // all tracked factors; highlighted = present
  entries: Entry[]; // oldest first (timeline grows)
  risk: RiskAssessment | null; // null until first assessment; the primary (embedding) model's when scored
  /** Every trained model's full-window prediction, embedding first, for side-by-side display. Empty or omitted for a
   *  patient the models have not scored. */
  model_risks?: RiskAssessment[];
  decision?: Decision | null; // the primary risk as a binary call with a confidence
  narrow_decision?: Decision | null;
  disagreement?: Disagreement | null; // narrow vs embedding at the full window
}

// ---- SMS alerts (contract: GET /cases/{case_id}/alerts) ----

/** One logged SMS alert: the rule evaluation and message for one crossing. */
export interface Alert {
  alert_id: string; // stable id, uuid hex
  score_before: number | null; // previous assessment's score; null when the first assessment triggered
  score_after: number; // score of the assessment that triggered the alert
  score_threshold: number; // threshold in effect when the rule was evaluated
  trigger_title: string; // title of the entry that triggered ("Initial intake" at case creation)
  message: string; // exact SMS text sent (or that would have been sent, when skipped)
  status: "sent" | "failed" | "skipped";
  created_at: string; // ISO timestamp
}

// ---- Patient picker (contract: GET /patients) ----

/** A model's full-window risk for one patient (one entry per model in the picker). */
export interface ModelScore {
  model: string; // "embedding", "embedding-narrow", or "mock" for a patient the models cannot score yet
  score: number; // 0..1
}

/** Picker sort orders (contract: GET /patients?sort=). */
export type PatientSort = "recent" | "risk" | "name";

export interface PatientSummary {
  case_id: string; // open it with GET /cases/{case_id}
  name: string | null;
  age: number | null;
  sex: Sex;
  source: string; // "app" for patients created in the UI; otherwise the imported dataset's name
  source_ref: string | null; // the dataset's own id for an imported patient
  hospital_num: number | null;
  summary: string | null; // admission reason, or the start of the intake note
  risks: ModelScore[]; // display order, embedding first; empty until any assessment exists
  alerted_at: string | null; // created_at of the patient's latest SMS alert; null when they have never alerted
  flagged?: boolean | null; // either trained model crossed the review threshold
  embedding_flagged?: boolean | null;
  narrow_flagged?: boolean | null;
  flag?: FlagKind | null; // narrow-vs-embedding disagreement at the full window
  waiting?: boolean | null; // with as_of: true while the shared clock is inside the patient's scored window
  // (the waiting queue); false once it closes (a recorded patient). Null or omitted without a clock.
  created_at: string; // ISO timestamp
  updated_at: string; // ISO timestamp
}

export interface PatientList {
  items: PatientSummary[];
  total: number; // matches for the query, across all pages
  limit: number;
  offset: number;
}

export interface AdmissionWindow {
  case_id: string;
  starts_at: string;
  ends_at: string;
}

export interface SimulationClock {
  starts_at: string | null;
  ends_at: string | null;
  admissions: AdmissionWindow[];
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

export interface FactorOverview {
  text: string | null;
  factor_keys: string[];
}

/** The one-line patient brief for the summary ticker (contract: POST /cases/{id}/brief). */
export interface PatientBrief {
  text: string; // canonical English — age, sex and the documented findings in natural prose; translated for display
}

/** The one-sentence patient description for the summary bar (contract: GET /cases/{id}/description). */
export interface PatientDescription {
  text: string; // canonical English — age, sex, admission reasons and presenting complaint in one sentence; translated for display
}

export interface Guidance {
  narrative: string; // guideline context for the clinician; claims carry markers [1]..[n]
  citations: Citation[]; // citations[i] backs marker [i+1]; quotes verbatim, machine-validated
  model: string; // Cohere chat model id, or "mock" from the frontend mock adapter
}

// ---- Guideline-based next steps (contract: GET /cases/{id}/next-steps) ----

export type NextStepCategory = "medication" | "follow_up" | "lifestyle";
export type NextStepPriority = "high" | "moderate" | "routine";

export interface NextStep {
  id: string; // stable within the response; keys the clinician's "reviewed" checkbox
  category: NextStepCategory;
  priority: NextStepPriority;
  action: string; // short imperative, e.g. "Initiate moderate-intensity statin therapy"
  detail: string | null; // target / dosing / timing detail
  rationale: string; // short clinician-facing rationale, canonical English
  factor_key: string | null; // tracked risk factor this step speaks to, or null
  citation: Citation | null; // machine-validated verbatim guideline excerpt
}

export interface NextSteps {
  steps: NextStep[]; // grouped client-side by category, most important first within each
  model: string; // Cohere chat model id, or "mock" from the frontend mock adapter
}

// ---- Request bodies (contract: POST /cases, POST /cases/{id}/entries) ----

export interface CreateCaseRequest {
  name?: string;
  age?: number;
  sex?: Sex;
  intake_note: string;
  triage?: TriageAssessmentInput;
}

export type TriageVital = "systolic_bp" | "diastolic_bp" | "heart_rate" | "respiratory_rate"
  | "temperature_c" | "oxygen_saturation";

export interface TriageFinding {
  label: string;
  value: string;
}

export type TriageAssessmentInput = Partial<Record<TriageVital, number>> & {
  assessed_at: string;
  complaint?: string;
  narrative?: string;
  medical_history: string[];
  medications: string[];
  allergies?: string;
  social_history?: string;
  family_history?: string;
  other_findings?: string;
  additional_findings: TriageFinding[];
  source_text?: string;
};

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

export interface TriageDraft {
  source_text: string;
  intake: (IntakeParseResult & Partial<Record<TriageVital, number | null>> & {
    assessed_at_local?: string | null;
    additional_findings?: TriageFinding[];
  }) | null;
  matches: Pick<PatientSummary, "case_id" | "name" | "age" | "sex">[];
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
  physical_exam: string | null;
  imaging_findings: string | null;
  remaining_text: string;
}

export type DocumentKind = "triage" | "ecg" | "history_physical" | "medications" | "laboratory" | "troponin" | "imaging" | "other";

/** Model-ready evidence read from a document (contract: POST /cases/{id}/document-parse). */
export interface DocumentLab {
  test_name: string; value: number; unit: string; note_value: string; quote: string;
  collected_at: string | null; result_id: string; resulted_at: string | null; already_recorded: boolean;
}
export interface DocumentEcg {
  findings: Record<string, string>; quote: string; performed_at: string | null; already_recorded: boolean;
}
export interface DocumentDraft {
  document_type: DocumentKind;
  title: string;
  document_time: string | null; // when the document says it was written (UTC)
  stamps: { label: string; at: string }[];
  source_text: string;
  entry: EntryParseResult | null; // null when the form mapping failed: source_text is still returned
  labs: DocumentLab[];
  ecgs: DocumentEcg[];
  rejected: { quote: string; reason: string }[];
  warnings: string[];
}

export type AddEntryType = Exclude<EntryType, "intake">;

export interface AddEntryRequest {
  type: AddEntryType;
  title: string;
  content: string;
  /** When the documented event happened (ISO); defaults to now. Keeps a past record's notes on its own timeline. */
  occurred_at?: string;
  triage?: TriageAssessmentInput;
}

export type ReviewAction = "review" | "acknowledge" | "escalate" | "return_to_queue" | "left";
export type EstimateStatus = "current" | "pending" | "failed" | "unavailable";

export interface ReviewRow extends PatientSummary {
  review_state: "waiting" | "reviewing" | "reviewed" | "left";
  escalated: boolean;
  triage_acuity: number | null;
  estimate_status: EstimateStatus;
  score_as_of: string | null;
  queue_rank: number | null;
  had_mi: boolean | null;
  received_mi_attention: boolean | null;
  /** Why the row sits where it does in the queue (the backend's priority band). */
  priority_reason:
    | "escalated"
    | "ctas_immediate"
    | "flagged"
    | "estimate_pending"
    | "score"
    | "unscored"
    | null;
}

export interface ReviewPage extends PatientList {
  items: ReviewRow[];
  waiting_total: number;
  ranking: "local" | "cohere";
  reranked_count: number;
}

export interface ScoreStatus {
  status: "pending" | "ready" | "failed" | null;
  revision: number | null;
}

export type ReviewedEvidence =
  | { kind: "lab"; result_id: string; test_name: string; value: number; collected_at: string; resulted_at: string }
  | { kind: "ecg"; performed_at: string; findings: Record<string, string> };

export interface ReviewEvent {
  action: ReviewAction;
  operator_label: string;
  reason: string | null;
  effective_at: string;
  recorded_at: string;
  model_probability: number | null;
  model_cutoff_hours: number | null;
  clinician_confirmed_mi: boolean | null;
  received_mi_attention: boolean | null;
}
