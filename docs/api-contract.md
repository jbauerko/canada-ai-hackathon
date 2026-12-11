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

interface PatientCase {
  case_id: string;
  profile: PatientProfile;
  risk_factors: RiskFactor[];   // all tracked factors; highlighted = present
  entries: Entry[];             // oldest first (timeline grows)
  risk: RiskAssessment | null;  // null until first assessment; the embedding model's when it has scored the patient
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
  created_at: string;       // ISO timestamp
  updated_at: string;       // last note or assessment; the list is sorted by this, newest first
}

interface PatientList {
  items: PatientSummary[];
  total: number;            // matches for the query across all pages
  limit: number;
  offset: number;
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
```

## Endpoints (base URL: `http://localhost:8000`)

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/cases` | `{ name?, age?, sex?, intake_note: string }` | `PatientCase` — creates profile, adds intake entry, extracts risk factors (Cohere), first risk assessment |
| GET | `/cases/{case_id}` | — | `PatientCase` |
| POST | `/cases/{case_id}/entries` | `{ type: "visit"\|"lab"\|"diagnostic", title, content }` | `PatientCase` — appends entry, re-extracts/merges factors, re-assesses risk |
| DELETE | `/cases/{case_id}` | — | `{ ok: true }` — deletes the patient and every stored row about them (entries, factors, assessments, predictions, structured record) |
| GET | `/patients?q=&limit=50&offset=0&sort=recent` | — | `PatientList` — the patient picker. `q` (max 100 chars) matches name, case id prefix, source id, admission reason or intake note, case-insensitively; `limit` 1..200; `offset` >= 0; `sort` is `recent` (default: most recently active first), `risk` (the primary model's full-window score, highest first, falling back to the latest assessment, unscored last) or `name` (alphabetical, unnamed last) |
| POST | `/transcribe` | multipart/form-data: `file` (audio recording), `language` (ISO-639-1 code, default `"en"`) | `TranscribeResponse` — dictation: speech-to-text via Cohere Transcribe; the transcript fills the Add-entry form's content for clinician review |
| POST | `/vision` | multipart/form-data: `file` (photo: png, jpeg, webp, or non-animated gif) | `VisionResponse` — photo intake: the vision model transcribes the text visible in an ECG/lab photo; the transcription fills the Add-entry form's content for clinician review |
| POST | `/translate` | `TranslateRequest` | `TranslateResponse` — batched translation for UI display via the Cohere translate model; canonical data stays English |
| GET | `/benchmarks/unmasked-baseline` | — | `BaselineBenchmark` — footnote data; 404 until `scripts/score_patients.py` has computed it |
| GET | `/cases/{case_id}/predictions` | — | `ModelPrediction[]` — every stored prediction (all models, all cutoff hours); empty for a patient with no structured record |
| GET | `/cases/{case_id}/snapshot?hours=h` | — | `Snapshot` — the patient `h` hours after presentation (0–6, default 6): only the data known by then and each model's prediction at that moment. `h` snaps down to the latest scored cutoff and the data uses the snapped time, so the two always agree. A lab counts once collected **and** resulted; one not yet resulted is `pending` with `value: null`. 404 for an unknown patient or one with no time-resolved record (e.g. created from a note); 422 for `h` outside 0–6 |
| GET | `/cases/{case_id}/risk` | — | `RiskAssessment` |
| GET | `/cases/{case_id}/guidance` | — | `Guidance` — guideline-context card: retrieves corpus passages for the present factors, Command+ writes the narrative, every citation machine-validated verbatim |
| GET | `/cases/{case_id}/alerts` | — | `Alert[]` — the case's SMS alert log, newest first |
| GET | `/health` | — | `{ ok: true }`; 503 when the patient database is unavailable |

Errors: unknown case → 404; database busy or unavailable → 503; invalid body → 422; upstream Cohere failure → 502; still rate-limited after retries → 503.

## Behavioral rules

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
  do not change these risks yet, because notes cannot be fed to the models until extraction produces their raw
  table schema.
- **Unmasked baseline (comparison only).** `scripts/score_patients.py` also runs `base-unmasked`, the same model trained
  without masking (complete records only), on every patient at every cutoff hour and stores its predictions with the
  other models' (`/cases/{id}/predictions`, `/cases/{id}/snapshot`). It exists to show what masking buys, not as clinical
  information: it is never a risk panel, a list score or `risk` (`model_risks` and the patient list's `risks` exclude
  it), and the UI draws it only as muted bars behind the trend chart, labelled "comparison only". The trend chart shows
  nothing after the slider's hour (lines, bars and event markers all stop there). The cohort-wide comparison (the share
  of MIs each model finds in its top 10% of patients, percentages only) is kept in `model/benchmarks/` and served at
  `GET /benchmarks/unmasked-baseline`, and printed by the scoring script; the UI does not use it.
- **No outcome is stored.** Whether a patient actually had an MI is never written to the database. The scoring
  script reads it from the dataset's label files only to compute the aggregate accuracy report.

- **Extraction** uses Cohere (fast model `north-internal-experimental`,
  structured JSON output) and returns one `RiskFactor` per tracked factor
  key; `present: true` only when supported by a verbatim `quote`.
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
- Transcribe errors: empty audio → 422; audio > 25 MB → 413; unsupported or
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
- **Translation** (`POST /translate`): one batched `co.chat` call per request
  via the translate model (`COHERE_TRANSLATE_MODEL` =
  `north-small-translate-1.0`; the model rejects `response_format`, so the JSON
  shape is prompt-enforced and strictly validated, retrying HTTP 429 with
  exponential backoff). Results are cached in memory keyed
  `(text, target_language)`, so repeated strings skip the API. A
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
  (`COHERE_CHAT_MODEL`; temperature 0; JSON-schema-forced output).
- **Citations are machine-validated verbatim**: each citation must quote an
  exact substring of the retrieved passage it names; the backend drops any
  citation that fails and renumbers the narrative markers. A citation
  cannot be fabricated.
- Guidance narrative rules (prompt-enforced): ground every guideline
  statement in a provided passage; never mention scores, probabilities, or
  risk levels; never evaluate the patient's risk; English only; address the
  clinician.
- Guidance display: citation `quote`s are verbatim guideline text and are
  never translated; the narrative may be translated client-side via
  `POST /translate` (canonical English is the source of truth).
- Guidance errors: unknown case → 404; empty retrieval or upstream Cohere
  failure → 502; still rate-limited after retries → 503.
- **SMS alerting** (Twilio, outbound only): after every assessment the
  backend commits — case creation and each entry — the alert rule is
  evaluated against the assessment just written, in a background task.
  Alerting never blocks or fails the triggering request: a Twilio error is
  recorded on the alert row, never surfaced as a 5xx.
- **Rule**: fire when `score >= ALERT_THRESHOLD` (default 0.7) and at
  least one of: no alert exists yet for the case; the previous
  assessment scored below the threshold (an upward crossing); or the
  score has climbed another `ALERT_RE_DELTA` (default 0.1) above the
  last alert's `score_after`. Any assessment below the threshold re-arms
  the crossing, so a second dip-and-rise alerts again.
- **Message**: `MI RISK ALERT — {name} (case {case_id[:4]}): risk
  {score_after}, up from {score_before} after "{trigger_title}".
  Threshold {threshold}. Open the case in MI Risk.` — with `patient` in
  place of a null name and the `after "{trigger_title}"` clause alone (no
  "up from") when `score_before` is null. One SMS segment.
- **Statuses**: `sent` (Twilio accepted), `failed` (Twilio rejected;
  error detail stored), `skipped` (no Twilio credentials or no
  recipients configured — the rule still evaluated and is logged, so
  the feature is observable without a live number).
- **Config**: `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
  `TWILIO_PHONE_NUMBER` (sender), `ALERT_PHONE_NUMBERS`
  (comma-separated recipients), `ALERT_THRESHOLD`, `ALERT_RE_DELTA`.
- **Alerts are case data**: the `alerts` table is deleted with the case
  (cascade), like every other row about the patient.
- GET `/cases/{case_id}/alerts` errors: unknown case → 404.
- Frontend may run against a mock adapter when the backend is unreachable,
  but the types and endpoints must match this contract exactly. The mock
  adapter serves a canned `Guidance` with `model: "mock"`.
