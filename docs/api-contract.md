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
  contribution: number;    // signed log-odds contribution
  value: number | boolean | null;
}

interface RiskAssessment {
  score: number;           // 0..1 predicted acute-MI probability
  ci_lower: number;        // 0..1
  ci_upper: number;        // 0..1
  drivers: Driver[];       // sorted by |contribution| desc
  imputed_fields: string[];// unknown inputs that widened the CI
  model: string;           // "mock" until real artifact lands
  assessed_at: string;     // ISO timestamp
}

interface PatientCase {
  case_id: string;
  profile: PatientProfile;
  risk_factors: RiskFactor[];   // all tracked factors; highlighted = present
  entries: Entry[];             // oldest first (timeline grows)
  risk: RiskAssessment | null;  // null until first assessment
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
| POST | `/transcribe` | multipart/form-data: `file` (audio recording), `language` (ISO-639-1 code, default `"en"`) | `TranscribeResponse` — dictation: speech-to-text via Cohere Transcribe; the transcript fills the Add-entry form's content for clinician review |
| POST | `/vision` | multipart/form-data: `file` (photo: png, jpeg, webp, or non-animated gif) | `VisionResponse` — photo intake: the vision model transcribes the text visible in an ECG/lab photo; the transcription fills the Add-entry form's content for clinician review |
| POST | `/translate` | `TranslateRequest` | `TranslateResponse` — batched translation for UI display via the Cohere translate model; canonical data stays English |
| GET | `/cases/{case_id}/risk` | — | `RiskAssessment` |
| GET | `/cases/{case_id}/guidance` | — | `Guidance` — guideline-context card: retrieves corpus passages for the present factors, Command+ writes the narrative, every citation machine-validated verbatim |
| GET | `/health` | — | `{ ok: true }` |

Errors: unknown case → 404; invalid body → 422; upstream Cohere failure → 502; still rate-limited after retries → 503.

## Behavioral rules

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
- Frontend may run against a mock adapter when the backend is unreachable,
  but the types and endpoints must match this contract exactly. The mock
  adapter serves a canned `Guidance` with `model: "mock"`.
