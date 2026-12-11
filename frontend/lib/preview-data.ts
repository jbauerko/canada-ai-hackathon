/**
 * DESIGN-MOCK FIXTURE for the /preview page (frontend rebuild proposal).
 *
 * Everything here is canned data for layout review only — the page never
 * calls the backend. Shapes that exist today (PatientCase, Entry,
 * RiskAssessment, RiskFactor) mirror docs/api-contract.md exactly. The
 * `NextStep` type and `RESOURCE_TEMPLATES` are PROPOSED additions:
 *
 *  - NextStep: there is no backend endpoint yet that returns structured
 *    guideline next steps (the current GET /cases/{id}/guidance returns a
 *    narrative paragraph + citations only). The mock shows the target
 *    design; the endpoint + schema are the flagged backend gap.
 *  - RESOURCE_TEMPLATES: pure client-side prefill templates for the
 *    add-resource form; no backend support needed.
 *
 * TODO(i18n): the /preview page is intentionally English-only for design
 * review. Production rebuild wires these strings into lib/i18n (en/fr/hi/pa).
 */

import type {
  AddEntryType,
  PatientCase,
  PatientProfile,
  RiskAssessment,
} from "./types";

// ---------------------------------------------------------------------------
// Proposed contract extension: structured guideline next steps
// ---------------------------------------------------------------------------

export type NextStepCategory = "medication" | "lifestyle" | "follow_up";
export type NextStepPriority = "high" | "moderate" | "routine";

export interface NextStepCitation {
  source: string; // corpus file name, e.g. "ccs-secondary-prevention-pathway.md"
  section: string; // guideline section heading, or "page N"
  quote: string; // verbatim guideline excerpt (ILLUSTRATIVE until the real RAG endpoint exists)
  url: string | null; // corpus source URL when the document declares one
}

export interface NextStep {
  id: string;
  category: NextStepCategory;
  priority: NextStepPriority;
  action: string; // e.g. "Initiate moderate-intensity statin therapy"
  detail: string | null; // target / dosing / timing detail
  rationale: string; // short clinician-facing rationale
  factor_key: string | null; // tracked risk factor this step speaks to, or null
  citation: NextStepCitation | null;
}

// ---------------------------------------------------------------------------
// Proposed contract extension: score history across the growing timeline
// ---------------------------------------------------------------------------

/**
 * One point of the risk-estimate evolution (PROPOSED backend gap: the
 * `risk_assessments` table already keeps every assessment — see
 * backend/app/db.py — but the API only exposes the latest via
 * GET /cases/{id}/risk. A `GET /cases/{id}/risk/history` would back this
 * shape directly.)
 */
export interface ScoreHistoryPoint {
  label: string; // short timeline-event label, e.g. "Intake"
  assessed_at: string; // ISO timestamp
  score: number; // 0..1
  ci_lower: number; // 0..1
  ci_upper: number; // 0..1
}

/** The preview patient's estimate as each piece of evidence arrived.
 *  The story: the point estimate climbs as factors are documented while the
 *  confidence interval narrows — uncertainty is resolved, not hidden. */
export const PREVIEW_RISK_HISTORY: ScoreHistoryPoint[] = [
  {
    label: "Intake",
    assessed_at: "2026-11-26T09:16:00Z",
    score: 0.18,
    ci_lower: 0.06,
    ci_upper: 0.4,
  },
  {
    label: "Visit",
    assessed_at: "2026-12-01T10:41:00Z",
    score: 0.26,
    ci_lower: 0.13,
    ci_upper: 0.44,
  },
  {
    label: "Lipids",
    assessed_at: "2026-12-02T14:31:00Z",
    score: 0.33,
    ci_lower: 0.19,
    ci_upper: 0.52,
  },
  {
    label: "ECG",
    assessed_at: "2026-12-04T08:46:00Z",
    score: 0.38,
    ci_lower: 0.24,
    ci_upper: 0.56,
  },
  {
    label: "Consult",
    assessed_at: "2026-12-08T13:01:00Z",
    score: 0.4,
    ci_lower: 0.26,
    ci_upper: 0.57,
  },
  {
    label: "Stress echo",
    assessed_at: "2026-12-09T11:45:00Z",
    score: 0.42,
    ci_lower: 0.28,
    ci_upper: 0.58,
  },
];

// ---------------------------------------------------------------------------
// Canned case data (mirrors the API contract shapes)
// ---------------------------------------------------------------------------

/** The preview risk assessment, also embedded in PREVIEW_CASE. Exported
 *  separately so the /preview page can use it without a null check. */
export const PREVIEW_RISK: RiskAssessment = {
  score: 0.42,
  ci_lower: 0.28,
  ci_upper: 0.58,
  drivers: [
    { feature: "age", contribution: 1.24, value: 67 },
    { feature: "smoking", contribution: 0.71, value: true },
    { feature: "hypertension", contribution: 0.55, value: true },
    { feature: "hyperlipidemia", contribution: 0.46, value: 4.9 },
    { feature: "family_history_cad", contribution: 0.41, value: true },
    { feature: "obesity", contribution: 0.22, value: true },
    { feature: "diabetes", contribution: 0.03, value: null },
  ],
  imputed_fields: ["diabetes", "systolic_bp", "physical_activity", "ckd"],
  model: "mock",
  assessed_at: "2026-12-09T11:45:00Z",
};

export const PREVIEW_CASE: PatientCase = {
  case_id: "preview-case-7f3a2b",
  profile: {
    name: "Robert Marchand",
    age: 67,
    sex: "male",
  },
  risk_factors: [
    {
      key: "smoking",
      label: "Former smoker",
      present: true,
      value: "20 pack-years, quit 8 years ago",
      quote: "Former smoker: smoked 1 pack per day for 20 years, quit 8 years ago.",
      updated_at: "2026-11-26T09:20:00Z",
    },
    {
      key: "hypertension",
      label: "Hypertension",
      present: true,
      value: "Diagnosed 2015, on lisinopril 10 mg daily",
      quote: "Hypertension diagnosed in 2015, managed with lisinopril 10 mg daily.",
      updated_at: "2026-11-26T09:20:00Z",
    },
    {
      key: "hyperlipidemia",
      label: "Dyslipidemia (elevated LDL)",
      present: true,
      value: "LDL 4.9 mmol/L (Dec 2026)",
      quote:
        "Fasting lipid panel: total cholesterol 6.7 mmol/L, LDL 4.9 mmol/L, HDL 0.9 mmol/L, triglycerides 2.1 mmol/L.",
      updated_at: "2026-12-02T14:35:00Z",
    },
    {
      key: "family_history_cad",
      label: "Family history of premature CAD",
      present: true,
      value: "Father — MI at age 58",
      quote: "Father suffered a myocardial infarction at age 58.",
      updated_at: "2026-11-26T09:20:00Z",
    },
    {
      key: "obesity",
      label: "Obesity (BMI 30+)",
      present: true,
      value: "BMI 32 kg/m²",
      quote: "Weight 94 kg, height 171 cm (BMI 32 kg/m²).",
      updated_at: "2026-12-01T10:45:00Z",
    },
    {
      key: "age_over_65",
      label: "Age over 65",
      present: true,
      value: "67 years",
      quote: "Patient is a 67-year-old male presenting for cardiovascular risk assessment.",
      updated_at: "2026-11-26T09:20:00Z",
    },
    {
      key: "diabetes",
      label: "Diabetes",
      present: false,
      value: null,
      quote: null,
      updated_at: "2026-12-02T14:35:00Z",
    },
    {
      key: "prior_mi",
      label: "Prior myocardial infarction",
      present: false,
      value: null,
      quote: null,
      updated_at: "2026-11-26T09:20:00Z",
    },
    {
      key: "ckd",
      label: "Chronic kidney disease",
      present: false,
      value: null,
      quote: null,
      updated_at: "2026-11-26T09:20:00Z",
    },
    {
      key: "alcohol_use",
      label: "Alcohol use",
      present: false,
      value: null,
      quote: null,
      updated_at: "2026-11-26T09:20:00Z",
    },
  ],
  entries: [
    {
      entry_id: "preview-entry-1",
      type: "intake",
      title: "Initial intake",
      content:
        "Patient is a 67-year-old male presenting for cardiovascular risk assessment. " +
        "Former smoker: smoked 1 pack per day for 20 years, quit 8 years ago. " +
        "Hypertension diagnosed in 2015, managed with lisinopril 10 mg daily. " +
        "Reports occasional exertional chest pressure relieved by rest. " +
        "Father suffered a myocardial infarction at age 58. " +
        "No known diabetes; no lipid panel on file. Walks 30 minutes most days.",
      created_at: "2026-11-26T09:15:00Z",
      language: "en",
    },
    {
      entry_id: "preview-entry-2",
      type: "visit",
      title: "Family physician follow-up",
      content:
        "Patient reports occasional exertional chest pressure over the past two months, " +
        "relieved by 2–3 minutes of rest. Weight 94 kg, height 171 cm (BMI 32 kg/m²). " +
        "BP 142/88 mm Hg, HR 76 bpm regular. Lisinopril continued at 10 mg daily. " +
        "Advised to keep a walking-symptom log; will review in two weeks.",
      created_at: "2026-12-01T10:40:00Z",
      language: "en",
    },
    {
      entry_id: "preview-entry-3",
      type: "lab",
      title: "Fasting lipid panel",
      content:
        "Fasting lipid panel: total cholesterol 6.7 mmol/L, LDL 4.9 mmol/L, " +
        "HDL 0.9 mmol/L, triglycerides 2.1 mmol/L. Fasting glucose 5.6 mmol/L.",
      created_at: "2026-12-02T14:30:00Z",
      language: "en",
    },
    {
      entry_id: "preview-entry-4",
      type: "diagnostic",
      title: "Resting 12-lead ECG",
      content:
        "Normal sinus rhythm at 72 bpm. No acute ST-segment elevation or depression. " +
        "QRS duration 96 ms. Early repolarization pattern in lateral leads. " +
        "No prior ECG on file for comparison.",
      created_at: "2026-12-04T08:20:00Z",
      language: "en",
    },
    {
      entry_id: "preview-entry-5",
      type: "lab",
      title: "High-sensitivity troponin I (serial)",
      content:
        "hs-cTnI 4 ng/L at 0 h and 5 ng/L at 3 h, both below the 99th-percentile " +
        "upper reference limit of 16 ng/L. No dynamic change consistent with acute " +
        "myocardial injury.",
      created_at: "2026-12-04T08:45:00Z",
      language: "en",
    },
    {
      entry_id: "preview-entry-6",
      type: "visit",
      title: "Cardiology consultation",
      content:
        "67-year-old male with stable exertional chest pressure, CCS Class II angina. " +
        "Risk factors: former smoker, hypertension, dyslipidemia, family history of " +
        "premature CAD. Examination unremarkable. Plan: exercise stress " +
        "echocardiogram; optimize medical therapy pending results.",
      created_at: "2026-12-08T13:00:00Z",
      language: "en",
    },
    {
      entry_id: "preview-entry-7",
      type: "diagnostic",
      title: "Exercise stress echocardiogram",
      content:
        "Bruce protocol: 6.5 METs achieved, stopped for chest discomfort at stage 2. " +
        "Blunted blood-pressure response. Peak-stress images show inducible hypokinesis " +
        "of the mid-anterior septum. Impression: positive for inducible ischemia, " +
        "moderate-sized anterior territory.",
      created_at: "2026-12-09T11:15:00Z",
      language: "en",
    },
  ],
  risk: PREVIEW_RISK,
};

// ---------------------------------------------------------------------------
// Structured guideline next steps — ILLUSTRATIVE target design
// ---------------------------------------------------------------------------

/**
 * Mock next-step recommendations for the preview patient.
 * Actions and rationale reflect CCS secondary-prevention themes, but the
 * citation quotes are ILLUSTRATIVE — the real endpoint will pull passages
 * from the RAG corpus with machine-validated verbatim citations.
 */
export const PREVIEW_NEXT_STEPS: NextStep[] = [
  {
    id: "step-statin",
    category: "medication",
    priority: "high",
    action: "Initiate moderate-intensity statin therapy",
    detail: "Titrate to LDL-C ≤ 2.0 mmol/L or ≥ 50% reduction from baseline",
    rationale:
      "LDL-C 4.9 mmol/L with multiple risk factors and objective evidence of inducible ischemia; statins are first-line for this profile.",
    factor_key: "hyperlipidemia",
    citation: {
      source: "ccs-secondary-prevention-pathway.md",
      section: "Lipid management",
      quote:
        "Lipid-lowering therapy should be initiated and titrated to achieve guideline-recommended LDL cholesterol targets, with statin therapy as first-line treatment.",
      url: null,
    },
  },
  {
    id: "step-asa",
    category: "medication",
    priority: "moderate",
    action: "Start low-dose ASA (81 mg daily) for stable angina",
    detail: "Revisit if bleeding risk factors emerge",
    rationale:
      "Stable angina with inducible ischemia; antiplatelet therapy is standard secondary prevention unless contraindicated.",
    factor_key: null,
    citation: {
      source: "cjc-2023-antiplatelet-focused-update.md",
      section: "Stable ischemic heart disease",
      quote:
        "In patients with stable ischemic heart disease, low-dose ASA is recommended for secondary prevention in the absence of contraindications.",
      url: null,
    },
  },
  {
    id: "step-anatomy",
    category: "follow_up",
    priority: "high",
    action: "Refer for coronary anatomy assessment (invasive or CT angiography)",
    detail: "Within 4–6 weeks; sooner if symptoms escalate",
    rationale:
      "Positive stress echocardiogram with moderate anterior-territory ischemia and a blunted blood-pressure response.",
    factor_key: null,
    citation: {
      source: "ccs-acs-secondary-prevention-pathway.pdf",
      section: "Page 6",
      quote:
        "Patients with stable angina and objective evidence of inducible ischemia should be considered for coronary anatomy assessment.",
      url: null,
    },
  },
  {
    id: "step-bp",
    category: "follow_up",
    priority: "moderate",
    action: "Optimize blood-pressure therapy",
    detail: "Target < 130/80 mm Hg",
    rationale: "BP 142/88 mm Hg despite lisinopril 10 mg daily.",
    factor_key: "hypertension",
    citation: {
      source: "ccs-spp-family-physicians-overview.pdf",
      section: "Blood pressure",
      quote:
        "Blood pressure should be treated to guideline-recommended targets, generally below 130/80 mm Hg, with timely follow-up to confirm control.",
      url: null,
    },
  },
  {
    id: "step-rehab",
    category: "lifestyle",
    priority: "routine",
    action: "Refer to structured cardiac rehabilitation / exercise program",
    detail: null,
    rationale:
      "Safe escalation of physical activity matters with known inducible ischemia; current activity is self-directed walking.",
    factor_key: "obesity",
    citation: {
      source: "ccs-secondary-prevention-pathway.md",
      section: "Cardiac rehabilitation",
      quote:
        "Patients with stable coronary disease should be offered comprehensive cardiac rehabilitation and exercise-based secondary prevention programs.",
      url: null,
    },
  },
  {
    id: "step-repeat-lipids",
    category: "follow_up",
    priority: "routine",
    action: "Repeat fasting lipid panel and liver enzymes at 3 months",
    detail: null,
    rationale: "Confirm statin response and tolerance before the next review.",
    factor_key: "hyperlipidemia",
    citation: null,
  },
];

// ---------------------------------------------------------------------------
// Add-resource prefill templates (client-side only — no backend support needed)
// ---------------------------------------------------------------------------

export interface ResourceTemplate {
  type: AddEntryType;
  label: string; // display label for the template picker
  title: string; // prefilled entry title
  /** Builds prefilled note content, stamped with the patient's identity. */
  buildContent: (profile: PatientProfile) => string;
}

function patientLine(profile: PatientProfile): string {
  const name = profile.name ?? "Unknown patient";
  const age = profile.age !== null ? `${profile.age}-year-old` : "";
  const sex = profile.sex === "male" ? "male" : profile.sex === "female" ? "female" : "";
  const descriptor = [age, sex].filter(Boolean).join(" ");
  return `Patient: ${name}${descriptor ? `, ${descriptor}` : ""}`;
}

export const RESOURCE_TEMPLATES: Record<AddEntryType, ResourceTemplate> = {
  visit: {
    type: "visit",
    label: "Patient visit",
    title: "Follow-up visit",
    buildContent: (profile) =>
      `${patientLine(profile)}\n` +
      "Reason for visit: \n" +
      "Vitals: BP __/__ mm Hg, HR __ bpm, RR __, Temp __ °C, SpO2 __%\n" +
      "Assessment: \n" +
      "Plan: ",
  },
  lab: {
    type: "lab",
    label: "Lab result",
    title: "Lab result",
    buildContent: (profile) =>
      `${patientLine(profile)}\n` +
      "Test: \n" +
      "Result: \n" +
      "Reference range: \n" +
      "Interpretation: ",
  },
  diagnostic: {
    type: "diagnostic",
    label: "Diagnostic report",
    title: "Diagnostic report",
    buildContent: (profile) =>
      `${patientLine(profile)}\n` +
      "Study: \n" +
      "Findings: \n" +
      "Impression: ",
  },
  other: {
    type: "other",
    label: "Note",
    title: "Note",
    buildContent: (profile) => `${patientLine(profile)}\n`,
  },
};
