# API Contract — Patient Profile System

Shared contract between the FastAPI backend and Next.js frontend.
The concept: a **patient profile that grows** as information arrives.
Initial intake highlights risk factors; new information entries (visit,
lab test, diagnostic) append to the profile and re-assess risk.

The Stage 1 risk model is developed externally; the backend wraps a
**mock** scorer behind the same contract until the real artifact lands.

## Types

```ts
type Sex = "male" | "female" | null;

interface PatientProfile {
  name: string | null;
  age: number | null;
  sex: Sex;
}

interface RiskFactor {
  key: string;            // stable slug, e.g. "smoking"
  label: string;           // display label, e.g. "Current smoker"
  present: boolean;        // true = factor found in patient info
  value: string | null;    // e.g. "20 pack-years"
  quote: string | null;    // verbatim evidence from the note (provenance)
  updated_at: string;      // ISO timestamp
}

type EntryType = "intake" | "visit" | "lab" | "diagnostic";

interface Entry {
  entry_id: string;
  type: EntryType;
  title: string;           // e.g. "Initial intake", "Cardiology follow-up"
  content: string;         // the original note text
  language: string | null; // ISO-639-1 of the note's detected language (null when unknown)
  created_at: string;      // ISO timestamp
  recorded_at: string | null; // the clinical assessment time (a triage note's assessed_at), null when the note has none
}

interface Driver {
  feature: string;         // e.g. "age", "smoking"
  contribution: number;    // signed; log-odds, or percentage points when driver_unit is "probability_points"
  value: number | boolean | null;
}

interface RiskAssessment {
  score: number;           // 0..1 predicted acute-MI probability
  ci_lower: number | null; // 0..1; null when the model gives a point estimate only
  ci_upper: number | null; // 0..1
  drivers: Driver[];       // sorted by |contribution| desc
  driver_unit: "log_odds" | "probability_points"; // unit of Driver.contribution
  imputed_fields: string[];// unknown inputs that widened the CI
  model: string;           // "mock" until real artifact lands
  assessed_at: string;     // ISO timestamp
}

interface ModelPrediction {
  model: string;           // "embedding" (primary) or "embedding-narrow"
  cutoff_hours: number;    // 0, 0.5, 1, 2, 3, 4 or 6: only evidence up to this hour is used
  probability: number;     // calibrated, 0..1
  baseline: number;        // the model's score with no evidence at that cutoff
  group_drivers: Record<string, number>;  // evidence group -> signed percentage points; sums to (probability - baseline) x 100
  top_features: [string, number][];       // the largest single features, same unit
  artifact_sha256: string; // fingerprint of the model files that produced it
  computed_at: string;     // ISO timestamp
}

interface Decision {            // a model's call as a binary with a confidence
  flagged: boolean;             // worth investigating: probability >= INVESTIGATE_THRESHOLD
  confidence: number;           // chance the call is right: the probability when flagged, one minus it when not
  probability: number;
  threshold: number;
}

type FlagKind = "none" | "narrow_exceeds" | "narrow_only" | "embedding_only";

interface Disagreement {        // narrow model (no ECG, no troponin) vs embedding model at one moment
  kind: FlagKind;               // precedence: narrow_exceeds > narrow_only > embedding_only > none
  embedding_flagged: boolean;
  narrow_flagged: boolean;
  delta: number;                // narrow probability minus embedding probability
  narrow_exceeds: boolean;      // delta >= DISAGREEMENT_MARGIN: something besides the ECG and troponin may be driving risk
  raises_flag: boolean;         // narrow_exceeds or narrow_only
  threshold: number;
  margin: number;
}

interface ModelFlags extends Disagreement {   // the flag as cached in the database, one per cutoff hour
  cutoff_hours: number;
  embedding_probability: number;
  narrow_probability: number;
  computed_at: string;
  stale: boolean;               // cached under thresholds that differ from the current configuration
}

interface PatientCase {
  case_id: string;
  entered_at: string | null;    // the recorded presentation time (imported patients) or chart creation time (app-created)
  presenting_complaint: string | null;
  profile: PatientProfile;
  risk_factors: RiskFactor[];   // all tracked factors; highlighted = present
  entries: Entry[];             // oldest first (timeline grows)
  risk: RiskAssessment | null;  // null until first assessment; the embedding model's when it has scored the patient
  decision: Decision | null;        // the primary risk as a binary call with a confidence
  narrow_decision: Decision | null; // the independent narrow model call
  disagreement: Disagreement | null;// narrow vs embedding at the full window; null unless both have scored
  model_risks: RiskAssessment[];// every trained model's full-window prediction, embedding first, for side-by-side
                            // display; [] for a patient the models have not scored
}

interface Alert {
  alert_id: string;         // stable id, uuid hex
  score_before: number | null;  // previous assessment's score; null when the first assessment triggered
  score_after: number;      // score of the assessment that triggered the alert
  score_threshold: number;  // threshold in effect when the rule was evaluated
  trigger_title: string;    // title of the entry that triggered ("Initial intake" at case creation)
  message: string;          // exact SMS text sent (or that would have been sent, when skipped)
  status: "sent" | "failed" | "skipped";
  created_at: string;       // ISO timestamp
}

interface PatientSummary {
  case_id: string;          // open it with GET /cases/{case_id}
  name: string | null;
  age: number | null;
  sex: Sex;
  source: string;           // "app" for patients created in the UI; otherwise the imported dataset's name
  source_ref: string | null;// the dataset's own id for an imported patient
  hospital_num: number | null;
  summary: string | null;   // admission reason, or the first 140 chars of the intake note
  risks: { model: string; score: number }[];  // one per model with a stored prediction, embedding first; the
                            // mock assessment's score for a patient the models cannot score yet; [] until any
  alerted_at: string | null;// created_at of the patient's latest SMS alert; null when they have never alerted
  flagged?: boolean | null;  // either trained model crossed the review threshold
  embedding_flagged?: boolean | null;
  narrow_flagged?: boolean | null;
  flag?: FlagKind | null;    // narrow-vs-embedding disagreement at the full window
  waiting?: boolean | null;  // with as_of: true while the shared clock is inside the patient's 6-hour scored
                             // window (the waiting queue); false once it closes (a recorded patient); null without as_of
  created_at: string;       // ISO timestamp
  updated_at: string;       // last note or assessment; the list is sorted by this, newest first
}

interface PatientList {
  items: PatientSummary[];
  total: number;            // matches for the query across all pages
  limit: number;
  offset: number;
}

interface SimulationClock {   // the cohort's shared time range: the simulation clock the UI scrubs
  starts_at: string | null;   // earliest patient entry (presentation or creation time); null with no patients
  ends_at: string | null;     // latest of: presentation + 6h scored window, app-created charts' creation time, any note's recorded time
  admissions: { case_id: string; starts_at: string; ends_at: string }[];
                             // simulated admission windows: inclusive presentation, exclusive end at +6h
}

interface TranscribeResponse {
  text: string;            // transcript of the submitted audio
}

interface VisionResponse {
  text: string;            // faithful transcription of the clinically relevant text visible in the image
}

interface TranslateRequest {
  texts: string[];         // 1..50 non-empty, non-whitespace strings
  target_language: string; // ISO-639-1 code, e.g. "fr"; "en" is the identity
}

interface TranslateResponse {
  translations: string[];   // translations[i] corresponds to texts[i]
  model: string;           // translate model id, or "identity" when target is "en"
}

interface BaselineBenchmark {
  baseline: string;           // "base-unmasked": the same kind of model trained without masking
  metric: string;             // "mi_found_in_top_10pct": percent of MIs found in each model's top 10% of patients
  patients: number;
  mi_cases: number;
  by_cutoff: { hours: number; found: Record<string, number> }[];  // model -> percent, per scored cutoff hour
}

interface Citation {
  factor_key: string | null; // tracked factor key this passage speaks to, or null for general context
  quote: string;             // verbatim excerpt of a retrieved guideline chunk (machine-validated)
  source: string;            // corpus file name, e.g. "ccs-secondary-prevention-pathway.md"
  section: string;           // guideline section heading, or "page N"
  url: string | null;        // corpus source URL when the document declares one
}

interface Guidance {
  narrative: string;     // guideline context for the clinician; claims carry markers [1]..[n]
  citations: Citation[]; // citations[i] backs marker [i+1]; quotes verbatim, machine-validated
  model: string;         // Command+ chat model id, or "mock" from the frontend mock adapter
}

interface NextStep {
  id: string;            // stable within the response ("step-1", "step-2", …); keys the clinician's reviewed checkbox
  category: "medication" | "follow_up" | "lifestyle";
  priority: "high" | "moderate" | "routine";
  action: string;        // short imperative, e.g. "Initiate moderate-intensity statin therapy"
  detail: string | null; // target / dosing / timing when the passages state one
  rationale: string;     // one or two clinician-facing sentences, canonical English
  factor_key: string | null; // tracked factor the step most directly addresses, or null when general
  citation: Citation | null; // machine-validated verbatim excerpt; null when the model's quote failed validation (the clinical text stays)
}

interface NextSteps {
  steps: NextStep[];      // most important first within each category; grouping is client-side
  model: string;         // Command+ chat model id, or "mock" from the frontend mock adapter
}

interface DriverNoteDriver {
  feature: string;          // evidence group (trained models) or factor slug (mock scorer)
  value?: number | boolean | null; // the scored value, when the driver has one
  contribution?: number;   // signed, in the assessment's driver unit
}

interface DriverNoteRequest {
  drivers: DriverNoteDriver[]; // 1..8, the assessment's top drivers
  hours?: number | null;  // the moment (0–6); null = the full window
  language?: string;       // ISO-639-1, accepted for compatibility
}

interface DriverNote {
  feature: string;  // matches the request's driver feature
  note: string;     // recorded evidence for this driver, empty if unavailable
}

interface DriverNoteResponse {
  notes: DriverNote[];
}
```

## Endpoints (base URL: `http://localhost:8000`)

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/cases` | `{ name?, age?, sex?, intake_note: string, triage? }` | `PatientCase` — creates profile, adds intake entry, extracts risk factors (Cohere), first risk assessment |
| GET | `/cases/{case_id}` | — | `PatientCase` |
| POST | `/cases/{case_id}/entries` | `{ type: "visit"\|"lab"\|"diagnostic", title, content, triage? }` | `PatientCase` — appends entry, re-extracts/merges factors, re-assesses risk |
| DELETE | `/cases/{case_id}` | — | `{ ok: true }` — deletes the patient and every stored row about them (entries, factors, assessments, predictions, structured record) |
| GET | `/patients?q=&limit=50&offset=0&sort=recent&as_of=` | — | `PatientList` — the patient picker. `q` (max 100 chars) matches name, case id prefix, source id, admission reason or intake note, case-insensitively; `limit` 1..200; `offset` >= 0; `sort` is `recent` (default: most recently active first), `risk` (the primary model's full-window score, highest first, falling back to the latest assessment, unscored last) or `name` (alphabetical, unnamed last). With `as_of` (an offset-aware ISO timestamp of the shared simulation clock) the list is time-aware instead: a patient enters at their own recorded triage time (presentation time, else chart creation), each score shown is the one saved latest at that moment, the order follows entry time (the sort does not apply), and each row's `waiting` says whether the clock is still inside that patient's 6-hour scored window (the waiting queue) or the window has closed (recorded) |
| GET | `/simulation-clock` | — | `SimulationClock` — the cohort's shared time range and simulated admission windows. Charts without a presentation time contribute to clock bounds through their creation and note times. |
| GET | `/review-queue?as_of=&q=&limit=20&offset=0&rerank=false` | — | Time-aware review order, model freshness, clinician review state, and ranking provenance. `total` and `waiting_total` count all search matches across batches. At six hours after arrival, a row leaves the active queue and loses its rank. Cohere reranks a bounded synthetic shortlist inside clinician-protected priority tiers before pagination. The local order is available immediately. |
| POST | `/cases/{case_id}/review` | `{ action, operator_label, reason?, as_of?, clinician_confirmed_mi?, received_mi_attention? }` | Records a review action with effective and recorded times, model artifact and probability. The optional outcome and attention fields apply to completed reviews and accept true, false, or null. Operator labels are self-reported. |
| GET | `/cases/{case_id}/review-history?as_of=` | — | Most recent review actions visible at the selected time. |
| GET | `/review-evidence/options` | — | Supported lab units and ECG vocabulary for reviewed entry. |
| POST | `/cases/{case_id}/reviewed-evidence` | Reviewed lab or ECG with its recording timestamps | Saves structured evidence and queues local trained-model inference in one transaction. |
| GET | `/cases/{case_id}/score-status` | — | Durable inference status and revision. |
| POST | `/cases/{case_id}/rescore` | — | Requests local scoring for an encounter with a recorded triage time. |
| POST | `/transcribe` | multipart/form-data: `file` (audio recording), `language` (ISO-639-1 code, default `"en"`) | `TranscribeResponse` — dictation: speech-to-text via Cohere Transcribe; the transcript fills the Add-entry form's content for clinician review |
| POST | `/vision` | multipart/form-data: `file` (photo: png, jpeg, webp, or non-animated gif) | `VisionResponse` — photo intake: the vision model transcribes the text visible in an ECG/lab photo; the transcription fills the Add-entry form's content for clinician review. Large photos are downscaled server-side to Cohere's high-detail reading range before the call (full-page dense documents exceed any chat budget — those are the Parse model's job) |
| POST | `/triage-parse` | multipart/form-data: `file` (PDF with up to 4 pages, JPG, PNG, or WebP, up to 10 MB) | `{ source_text, intake, matches }` — Cohere Parse transcription, editable intake fields, and possible existing charts matched by name for manual verification. Uploaded photos are downscaled server-side like PDF page renders (2 MB+ full-size scans otherwise time out or transcribe empty) |
| POST | `/triage-map` | `{ text: string }` (up to 20,000 characters) | Same response as `/triage-parse`. Runs field mapping on an existing transcription. |
| POST | `/translate` | `TranslateRequest` | `TranslateResponse` — batched translation for UI display via the Cohere translate model; canonical data stays English |
| GET | `/benchmarks/unmasked-baseline` | — | `BaselineBenchmark` — footnote data; 404 until `scripts/score_patients.py` has computed it |
| GET | `/config/thresholds` | — | `{ investigate, margin }` — the configured cut-offs |
| GET | `/cases/{case_id}/flags` | — | `ModelFlags[]` — the cached narrow-vs-embedding flag per cutoff hour (`stale` when the thresholds have changed since) |
| GET | `/cases/{case_id}/predictions` | — | `ModelPrediction[]` — every stored prediction (all models, all cutoff hours); empty for a patient with no structured record |
| GET | `/cases/{case_id}/snapshot?hours=h` | — | `Snapshot` — the patient `h` hours after presentation (0–6, default 6): only the data known by then and each model's prediction at that moment. `h` snaps down to the latest scored cutoff and the data uses the snapped time, so the two always agree. A lab counts once collected **and** resulted; one not yet resulted is `pending` with `value: null`. `driver_values` maps evidence groups to documented findings at the same cutoff; `driver_sources` maps the same groups to one sentence on which recorded resource (lab, ECG tracing, vitals measurement, triage record) supplied the value, for hover provenance. 404 for an unknown patient or one with no time-resolved record (e.g. created from a note); 422 for `h` outside 0–6 |
| GET | `/cases/{case_id}/simulation` | — | `Snapshot[]` — all recorded snapshots ordered by scored cutoff, with the same visibility rules as the single snapshot endpoint. Playback loads this once per record revision. Evidence after the last scored cutoff can appear in later frames with the previous prediction and its original driver values. 404 when the patient is unknown or has no time-resolved record |
| GET | `/cases/{case_id}/risk` | — | `RiskAssessment` |
| GET | `/cases/{case_id}/factor-overview` | — | `{ text: string \| null, factor_keys: string[] }` — short overview and ordered keys drawn from the case's present factors. The frontend adds the recorded age when the age factor is present. Text is null when there are no other factors. |
| POST | `/cases/{case_id}/evidence-draft` | `{ text: string }` (up to 20,000 characters) | `EvidenceDraft` — `{ labs: [{ kind: "lab", test_name, value, unit, note_value, quote, collected_at \| null }], ecgs: [{ kind: "ecg", findings, quote, performed_at \| null }], rejected: [{ quote, reason }], model }`. Cohere reads lab results and ECG findings from a note into the reviewed-evidence vocabulary to prefill `POST /cases/{case_id}/reviewed-evidence`; nothing is saved. Every draft's quote is verbatim in the note, lab values appear in their quote and are converted to the model's unit (e.g. troponin ng/mL → ng/L, creatinine mg/dL → µmol/L), ECG fields the note does not state stay unknown ("no ST elevation" never becomes Normal), and times are filled only from hours-after-presentation or a clock time. Failed drafts are listed in `rejected` with a reason. 404 unknown case; 502/503 as other Cohere routes |
| POST | `/cases/{case_id}/brief?as_of=` | — | `BriefResponse` — a one-line patient brief for the summary ticker and exports. The fast chat model summarizes age, sex and documented findings. The optional offset-aware `as_of` limits the documented factors to those recorded by that time. The reply is checked against the factor taxonomy and record numbers. |
| GET | `/cases/{case_id}/description` | — | `DescriptionResponse` — the summary bar's one-sentence patient description: the fast chat model writes age, sex, admission reasons and the presenting complaint as one natural sentence, checked like the brief (nothing undocumented, no invented numbers). With no reasons and no complaint the reply is deterministic demographics, no model call. Cached per inputs in the patient database (the `description` namespace), so repeats are served from SQLite. |
| GET | `/cases/{case_id}/guidance` | — | `Guidance` — guideline-context card: retrieves corpus passages for the present factors, Command+ writes the narrative, every citation machine-validated verbatim |
| GET | `/cases/{case_id}/next-steps` | — | `NextSteps` — guideline-based next-steps checklist for the clinician: 4–6 structured steps (medication / follow-up / lifestyle) with priority, rationale and one machine-validated citation each, grounded in `treatment_followup`-purpose corpus passages retrieved for the present factors |
| GET | `/cases/{case_id}/alerts` | — | `Alert[]` — the case's SMS alert log, newest first |
| POST | `/cases/{case_id}/driver-notes` | `DriverNoteRequest` | `DriverNoteResponse` — compatibility endpoint returning recorded evidence at the requested score cutoff. The chart reads values directly from `Snapshot.driver_values`; no generated explanation is involved |
| GET | `/health` | — | `{ ok: true }`; 503 when the patient database is unavailable |

Errors: unknown case → 404; database busy or unavailable → 503; invalid body → 422; upstream Cohere failure → 502; still rate-limited after retries → 503.

## Behavioral rules

- Triage upload produces a draft. PDF pages are rendered locally and sent as images to Cohere Parse. A schema-constrained text pass proposes editable fields and additional findings for review. If field mapping fails, the response still includes `source_text` with `intake: null`; the transcription can be used for manual entry or retried without another upload. Name matches are prompts to verify identity.
- The optional `triage` body carries an offset-aware `assessed_at`, the reviewed complaint, narrative, history, medications, allergies, social history, family history, other findings, numeric vitals, additional findings, and source transcription. Saving writes the note and `triage_assessments` row in the same transaction. Model-compatible vital rows use the assessment time as `vitals.measurement_time`. SpO₂ is kept in `triage_assessments.oxygen_saturation`. For a new case, the first assessment time serves as `patients.presentation_time`, and the complaint, narrative and history populate admission reasons and comorbidities in the model's vocabulary: exact matches and approved aliases first, then one enum-constrained Cohere mapping call for anything they miss (`app/vocabulary.py`; e.g. "SOB", "diaphoretic", "CKD stage 3a", "PAD"). A mapped reason must quote its evidence from the record and a mapped comorbidity must name a listed history item; anything else is dropped. The call runs alongside the note's extraction, before the write; if it fails, exact matches are used alone. The trained models still run through the batch scorer.

- **Persistence**: cases live in a SQLite database (`DATABASE_PATH`, default
  `backend/data/patients.sqlite3`), so they survive restarts. The schema is
  versioned (`app/db.py`); the server refuses to start on a corrupt file, a
  foreign-key violation, an edited migration, or a database from a newer
  version. Constraints are enforced by the database itself (age 0..130, sex,
  one intake note per patient, a factor is only `present` with a quote, score
  and interval within 0..1).
- **Writes are atomic**: creating a case or adding an entry stores the note,
  the merged risk factors and the new assessment in ONE transaction. Cohere
  extraction runs before any write, so an upstream failure leaves no
  half-created patient. Every assessment is kept (history); the latest one is
  returned as `risk`.
- **Raw patient data is stored in the models' own schema.** For a patient with a record, the database holds the
  HDN tables the Second Look models were trained on: `presentation_time`, `hospital_num`, `income_quintile`
  (NULL = the raw data's "NA") and `presenting_complaint` on the patient, plus `comorbidities`,
  `admission_reasons`, `ecg` (six columns, NULL when unknown), `vitals`, `labs` (value, unit, collection and result
  time) and `imaging`. Category values and units are enforced by the database (`app/hdn_schema.py`, migration 3),
  so a value outside the models' vocabulary cannot be stored. **Computed features** (lab statistics, first vitals,
  one-hot ECG, parsed symptoms, text scores) are derived from these tables by the kit when scoring and are never
  stored; only the resulting predictions are.
- **Imported patients** (`source` other than `"app"`, from `scripts/import_synthetic.py`) are mapped into that raw
  schema at import (`app/gemmi_mapping.py`). Only values with a real counterpart in the model's vocabulary are kept;
  the rest are dropped and counted in the import report, never guessed (an ECG row fills only the column it states).
  The intake note is rebuilt from the source record and still lists every comorbidity, and the app's 10 risk
  factors are derived from that list: a present factor quotes the condition, an absent one quotes the list that
  omits it, and factors the record does not cover (family history, prior MI, obesity, alcohol use) stay unknown.
- **Precomputed model predictions**: for imported patients, `scripts/score_patients.py` reshapes the structured
  record into the tables the Second Look models were trained on (`app/model_input.py`: only values with a real
  counterpart in the model's vocabulary are kept, everything else is dropped and counted, nothing is guessed),
  runs both models at every cutoff hour, and stores the result in `model_predictions` (one row per patient, model
  and cutoff; recomputing replaces it). Both models' full-window (6 h) predictions are shown side by side, the
  embedding model first: `model_risks` on the case (rendered as one risk panel per model) and `risks` on each
  picker row. `risk` stays the primary (embedding) model's prediction. Each prediction has `ci_lower`/`ci_upper`
  null and drivers in percentage points per evidence group; `embedding-narrow` is the same model blind to the
  ECG and troponin. Other cutoff hours are available at `/cases/{id}/predictions`. New notes on such a patient
  by themselves do not change these risks. Reviewed structured triage, labs, and ECGs enqueue local rescoring.
- **Unmasked baseline (comparison only).** `scripts/score_patients.py` also runs `base-unmasked`, the same model trained
  without masking (complete records only), on every patient at every cutoff hour and stores its predictions with the
  other models' (`/cases/{id}/predictions`, `/cases/{id}/snapshot`). It exists to show what masking buys, not as clinical
  information: it is never a risk panel, a list score or `risk` (`model_risks` and the patient list's `risks` exclude
  it), and the UI draws it only as muted bars behind the trend chart, labelled "comparison only". The trend chart shows
  nothing after the slider's hour (lines, bars and event markers all stop there). The cohort-wide comparison (the share
  of MIs each model finds in its top 10% of patients, percentages only) is kept in `model/benchmarks/` and served at
  `GET /benchmarks/unmasked-baseline`, and printed by the scoring script; the UI does not use it.
- **Binary calls and the disagreement flag.** The UI shows the embedding model's call as a binary ("worth investigating"
  or not) with a confidence, not a point estimate; `GET /cases/{id}` carries it as `decision`. The narrow model is shown
  only where it disagrees with the embedding model (`disagreement.kind != "none"`); `narrow_exceeds` (narrow higher by at
  least the margin) is the flag that raises attention. Two thresholds, both configurable by environment and validated at
  startup (a number strictly between 0 and 1): `INVESTIGATE_THRESHOLD` (default 0.10) and `DISAGREEMENT_MARGIN` (default
  0.10, probability points). Responses always follow the current configuration. The flag is also cached in
  `model_flags` (one row per patient and cutoff hour, with the thresholds it was computed under and both probabilities)
  whenever predictions are stored, so a consumer such as a reranker can parse it as its own field. After changing a
  threshold, run `python scripts/recompute_flags.py`: no model is re-run.
- Dataset outcomes stay in the label files. Processed synthetic encounters can display those labels at the end of the six-hour window. Clinician-recorded outcomes and MI-related attention are stored in the review history. The scorer does not use either as an input.

- **Extraction** uses Cohere (fast model `north-internal-experimental`,
  structured JSON output) and returns one `RiskFactor` per tracked factor
  key; `present: true` only when supported by a verbatim `quote`. Every quote
  is checked against the note before it is stored (`cohere_kit.grounding`):
  the stored quote is the note's own span; a quote that is not in the note is
  discarded and its factor treated as not mentioned in that note.
- Structured Cohere outputs are validated locally; one repair turn (the model
  sees its reply and the validation errors) precedes a 502.
- **Missing data is uncertainty, never silence**: unknown inputs land in
  `imputed_fields` and widen the confidence interval.
- **Risk score** comes from the mock scorer (clearly labeled `model:
  "mock"`); the real Stage 1 artifact must satisfy the same shape.
- **Dictation**: `POST /transcribe` sends one
  `co.audio.transcriptions.create` call (`COHERE_TRANSCRIBE_MODEL` =
  `cohere-transcribe-03-2026`, ISO-639-1 `language`), retrying HTTP 429 with
  exponential backoff. The transcript is reviewable text that fills the
  Add-entry form's content field — the clinician commits it as an entry, never
  the system (human-in-the-loop).
- Transcribe accepts the audio containers Cohere supports (flac, mp3, mpeg,
  mpga, ogg, wav). The browser records ogg/opus when available and converts
  anything else (webm, mp4, m4a…) to 16 kHz mono WAV before upload; the
  server sniffs extensionless uploads by magic bytes and rejects unknown
  formats.
- Transcribe errors: empty audio → 422; audio > 25 MB → 413; a 16-bit WAV
  with no sample above about -40 dBFS (no speech) → 422 before any Cohere call
  (speech models invent text for silence); unsupported or
  rejected audio format → 422; other upstream Cohere failure → 502; still
  rate-limited after retries → 503.
- **Photo intake** (`POST /vision`): one `co.chat` vision call per image
  (`COHERE_VISION_MODEL`, defaulting to `COHERE_CHAT_MODEL` =
  `command-a-plus-05-2026`, which accepts image inputs; `detail: "high"`
  because print is small), sending the photo as a base64 data-URL content
  block. The model transcribes the clinically relevant text visible in the
  photo verbatim (lab values, ECG measurements, printed interpretation)
  without interpretation, so the downstream extraction's provenance quotes
  stay machine-checkable against the reviewable entry content. The
  transcription fills the Add-entry form's content field — the clinician
  reviews and edits it before committing (human-in-the-loop, never
  auto-submitted).
- Vision accepts png, jpg/jpeg, webp, and non-animated gif; extensionless
  uploads are sniffed by magic bytes and unknown formats are rejected. The
  browser downsizes camera photos to JPEG (longest side <= 2048 px) before
  upload, mirroring the audio conversion. Vision errors: empty image → 422;
  image > 10 MB → 413 (Cohere caps a request at 20 MB total images);
  unsupported format → 422; upstream Cohere failure → 502; still
  rate-limited after retries → 503. A photo with no readable visible text →
  422 "No readable text found in the image" (the prompt makes the model
  return an exact sentinel the endpoint maps, instead of an opaque 502).
- **Translation** (`POST /translate`): single-text requests use the plain-text
  contract of `COHERE_TRANSLATE_MODEL`. Multi-text requests use
  `COHERE_TRANSLATE_BATCH_MODEL` with a JSON schema and output-count validation.
  Results are cached in memory by text, target language, and model. A
  `target_language` of `"en"` returns the texts unchanged with
  `model: "identity"`. Errors: invalid body → 422; upstream Cohere failure or
  malformed/incomplete model output → 502; still rate-limited after retries →
  503.
- **Translation is presentation-only**: canonical case data stays English.
  Translated text is never stored back into the case, ML features, or the RAG
  index, and `RiskFactor.quote` is verbatim provenance that is never
  translated.
- **Multilingual notes**: a note may be written in any language. Extraction
  copies `quote` verbatim in the note's original language, writes `value`
  summaries in English, and stamps the note's ISO-639-1 `language` on the
  entry (`null` only when undetectable).
- **Guideline context** (`GET /cases/{case_id}/guidance`): a context card,
  NOT an explanation of the score. The explanation of the score stays
  deterministic: `RiskAssessment.drivers` with signed log-odds
  contributions. The guidance call never receives the score, CI, drivers,
  or imputed fields — only demographics and present risk factors — so it
  cannot restate or reinterpret them.
- Guidance retrieval reuses the guideline RAG index (chunk → Embed v5 →
  Chroma → Rerank v5): the query is built from the present factors and the
  top-4 passages ground one `command-a-plus-05-2026` call
  (`COHERE_CHAT_MODEL`; temperature 0; JSON-schema-forced output; thinking
  bounded to 1,536 tokens, since this model always reasons and its thinking
  counts against `max_tokens`). Chroma recalls 30 candidates for Rerank, which
  also returns each passage's relevant spans. The index records the embed model
  and corpus it was built from and rebuilds itself when either changes.
- **Citations are machine-validated verbatim.** Each returned quote is an
  exact substring of the retrieved passage it names. If the model changed
  only whitespace or typography, the backend restores the original source text.
  If the model paraphrased, a Rerank relevant span of the same passage that
  holds at least 70% of the quote's words is cited instead (verbatim by
  construction). It drops quotes that fail validation and renumbers the
  narrative markers.
- Guidance narrative rules (prompt-enforced): ground every guideline
  statement in a provided passage; never mention scores, probabilities, or
  risk levels; never evaluate the patient's risk; English only; address the
  clinician.
- Guideline context and the generated patient summary load on demand. Model driver values come directly from the scoring snapshot. Chart navigation and playback use existing data. Non-English display translations are batched and canceled on case or language changes.
- Successful optional context responses are cached in memory for 10 minutes by their model and inputs. Duplicate requests share the generation already in progress. At most two distinct optional generation requests run concurrently. Optional Cohere calls use a shared time budget and skip automatic upstream retries.
- The app requests guidance when the user selects **Load guideline context**.
  Citation `quote`s are verbatim guideline text and are
  never translated; the narrative may be translated client-side via
  `POST /translate` (canonical English is the source of truth).
- Guidance errors: unknown case → 404; empty retrieval or upstream Cohere
  failure → 502; still rate-limited after retries → 503.
- **Next steps** (`GET /cases/{case_id}/next-steps`): the same guardrails and
  machinery as guideline context, applied to "what should the clinician do
  next": 4–6 steps across medication, follow-up and lifestyle, each with a
  category, priority, action, optional detail, rationale, the tracked factor
  it addresses, and one citation. The chat model never receives the score,
  CI, drivers, or imputed fields. Retrieval filters the guideline corpus to
  `purpose: "treatment_followup"` documents (top-4 passages); citation
  quotes are machine-validated verbatim with the same paraphrase fallback,
  and a step whose citation fails validation keeps its clinical text and
  loses the citation. Steps with no usable action or rationale drop whole.
  The response is cached like other optional context.
- The app requests next steps when the user selects **Load next steps**.
  Step text (action, detail, rationale) is canonical English translated
  client-side in one batched `/translate` call; citation `quote`s are
  verbatim guideline text and are never translated. The "reviewed" checkbox
  is local UI state — a read-through aid, not a recorded clinical action.
- Next-steps errors: unknown case → 404; empty retrieval, no usable steps,
  or upstream Cohere failure → 502; still rate-limited after retries → 503.
- **SMS alerting** (Twilio, outbound only): after every assessment the
  backend commits — case creation and each entry — the alert rule is
  evaluated against the assessment just written, in a background task.
  Alerting never blocks or fails the triggering request: a Twilio error is
  recorded on the alert row, never surfaced as a 5xx.
- **Rule**: fire when `score >= ALERT_THRESHOLD` (default 0.7) and the
  previous assessment scored below it — an upward crossing. The first
  assessment counts as a crossing; a later dip below the line and rise
  back over it is a new one.
- **Message** (header line, then the risk detail line):
  `MI RISK ALERT - {name} (case {case_id[:4]})` / `Risk {score_after},
  up from {score_before} after "{trigger_title}".` — with `patient` in
  place of a null name and the "up from" clause dropped when
  `score_before` is null. ASCII only, so a message stays GSM-7 and one
  160-char segment.
- **Statuses**: `sent` (Twilio accepted), `failed` (Twilio rejected;
  error detail stored), `skipped` (no Twilio credentials or no
  recipients configured — the rule still evaluated and is logged, so
  the feature is observable without a live number).
- **Config**: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
  `TWILIO_PHONE_NUMBER` (sender), `ALERT_PHONE_NUMBERS`
  (comma-separated recipients), `ALERT_THRESHOLD`.
- **Alerts are case data**: the `alerts` table is deleted with the case
  (cascade), like every other row about the patient.
- GET `/cases/{case_id}/alerts` errors: unknown case → 404.
- Frontend may run against a mock adapter when the backend is unreachable,
  but the types and endpoints must match this contract exactly. The mock
  adapter serves a canned `Guidance` and `NextSteps` with `model: "mock"`.
