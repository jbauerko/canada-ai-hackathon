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
```

## Endpoints (base URL: `http://localhost:8000`)

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/cases` | `{ name?, age?, sex?, intake_note: string }` | `PatientCase` — creates profile, adds intake entry, extracts risk factors (Cohere), first risk assessment |
| GET | `/cases/{case_id}` | — | `PatientCase` |
| POST | `/cases/{case_id}/entries` | `{ type: "visit"\|"lab"\|"diagnostic", title, content }` | `PatientCase` — appends entry, re-extracts/merges factors, re-assesses risk |
| GET | `/cases/{case_id}/risk` | — | `RiskAssessment` |
| GET | `/health` | — | `{ ok: true }` |

Errors: unknown case → 404; invalid body → 422.

## Behavioral rules

- **Extraction** uses Cohere (fast model `north-internal-experimental`,
  structured JSON output) and returns one `RiskFactor` per tracked factor
  key; `present: true` only when supported by a verbatim `quote`.
- **Missing data is uncertainty, never silence**: unknown inputs land in
  `imputed_fields` and widen the confidence interval.
- **Risk score** comes from the mock scorer (clearly labeled `model:
  "mock"`); the real Stage 1 artifact must satisfy the same shape.
- Frontend may run against a mock adapter when the backend is unreachable,
  but the types and endpoints must match this contract exactly.
