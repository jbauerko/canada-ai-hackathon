/**
 * Typed API client for the Patient Profile backend (see docs/api-contract.md).
 *
 * Base URL defaults to http://localhost:8000; override with NEXT_PUBLIC_API_BASE.
 *
 * MOCK ADAPTER FALLBACK
 * ---------------------
 * If the backend is unreachable (fetch fails at the network level — connection
 * refused, DNS, etc.), every function transparently falls back to an in-file
 * mock adapter so the UI is fully developable standalone. HTTP responses with
 * an error status (404 unknown case, 422 invalid body) mean the backend IS
 * reachable, so those are surfaced as real errors and never masked by mocks.
 *
 * The mock adapter keeps module-level in-memory state: creating a case seeds
 * a synthetic patient, and added entries append to the timeline, mirroring
 * the real endpoints' behavior. `isMockAdapter()` reports whether the last
 * call fell back, so the UI can display a "mock data" banner.
 */

import type {
  DocumentDraft,
  Sex,
  AddEntryRequest,
  Citation,
  Driver,
  Entry,
  EntryParseResult,
  FactorOverview,
  Guidance,
  IntakeParseResult,
  ModelFlags,
  ModelPrediction,
  NextStep,
  NextSteps,
  PatientCase,
  PatientList,
  PatientSort,
  PatientProfile,
  PatientSummary,
  PatientBrief,
  PatientDescription,
  RiskAssessment,
  ReviewAction,
  ReviewEvent,
  ReviewedEvidence,
  ReviewPage,
  ScoreStatus,
  SimulationClock,
  Snapshot,
  RiskFactor,
  CreateCaseRequest,
  TranscribeResponse,
  TriageDraft,
  TranslateResponse,
  VisionResponse,
} from "./types";

const API_BASE = (process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000").replace(/\/+$/, "");

// ---------------------------------------------------------------------------
// Low-level fetch helper
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function fetchResponse(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, init?.body == null
      ? init
      : { headers: { "Content-Type": "application/json" }, ...init });
  } catch (err) {
    if (init?.signal?.aborted) throw err;
    // Network-level failure: the backend is unreachable. Rethrow a sentinel
    // the callers below translate into a mock-adapter fallback.
    throw new ApiError(-1, "Backend unreachable");
  }
  return checkResponse(response);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await (await fetchResponse(path, init)).json()) as T;
}

/**
 * Multipart POST. Unlike `request`, no Content-Type header is set: the
 * browser must generate the multipart boundary itself.
 */
async function requestForm<T>(path: string, form: FormData, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { method: "POST", body: form, signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    // Network-level failure — same sentinel as `request`.
    throw new ApiError(-1, "Backend unreachable");
  }
  return (await (await checkResponse(response)).json()) as T;
}

/** Shared success/error handling: non-2xx → ApiError with the detail. */
async function checkResponse(response: Response): Promise<Response> {
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      // ignore body parse errors; keep the status-line detail
    }
    throw new ApiError(response.status, detail);
  }
  return response;
}

export interface ClinicalReport {
  title: string;
  subject: string;
  intro: string[];
  sections: { heading: string; lines: string[] }[];
}

export async function downloadClinicalReport(caseId: string, report: ClinicalReport): Promise<Blob> {
  const response = await fetchResponse(`/cases/${caseId}/exports/pdf`, {
    method: "POST",
    body: JSON.stringify(report),
  });
  return response.blob();
}

export function textClinicalExport(caseId: string, phone: string, text: string) {
  return request<{ queued: number; total: number }>(`/cases/${caseId}/exports/text`, {
    method: "POST",
    body: JSON.stringify({ phone, text }),
  });
}

/** The full report as one MMS carrying the report's own PDF. */
export function textClinicalPdf(caseId: string, phone: string, report: ClinicalReport) {
  return request<{ queued: number; total: number }>(`/cases/${caseId}/exports/mms`, {
    method: "POST",
    body: JSON.stringify({ phone, report }),
  });
}

/** True when `err` is the "backend unreachable" sentinel (fetch-level failure). */
function isUnreachable(err: unknown): boolean {
  return err instanceof ApiError && err.status === -1;
}

// ---------------------------------------------------------------------------
// Public API (mirrors the contract's endpoint table)
// ---------------------------------------------------------------------------

export async function createCase(body: CreateCaseRequest): Promise<PatientCase> {
  try {
    return await request<PatientCase>("/cases", {
      method: "POST",
      body: JSON.stringify(body),
    });
  } catch (err) {
    if (isUnreachable(err) && !body.triage) return mockCreateCase(body);
    throw err;
  }
}

export async function getCase(caseId: string): Promise<PatientCase> {
  try {
    return await request<PatientCase>(`/cases/${encodeURIComponent(caseId)}`);
  } catch (err) {
    if (isUnreachable(err)) return mockGetCase(caseId);
    throw err;
  }
}

export async function addEntry(caseId: string, body: AddEntryRequest): Promise<PatientCase> {
  try {
    return await request<PatientCase>(`/cases/${encodeURIComponent(caseId)}/entries`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  } catch (err) {
    if (isUnreachable(err) && !body.triage) return mockAddEntry(caseId, body);
    throw err;
  }
}

/** Read a PDF, scan or photo into one DocumentDraft per document in it (contract: POST /cases/{id}/document-parse). */
export async function parseDocuments(caseId: string, file: File, signal?: AbortSignal): Promise<DocumentDraft[]> {
  const form = new FormData();
  form.append("file", file, file.name);
  const batch = await requestForm<{ documents: DocumentDraft[] }>(
    `/cases/${encodeURIComponent(caseId)}/document-parse`, form, signal);
  return batch.documents;
}

/** A clinician's edit of a chart's basics (contract: PATCH /cases/{id}/profile). Only the keys sent change. */
export function updatePatient(caseId: string, body: {
  name?: string | null; age?: number | null; sex?: Sex | null; complaint?: string | null;
  weight_kg?: number | null; height_cm?: number | null;
}) {
  return request<PatientCase>(`/cases/${encodeURIComponent(caseId)}/profile`, { method: "PATCH", body: JSON.stringify(body) });
}

/** Delete a saved patient and every stored row about them (contract: DELETE /cases/{id}). */
export async function deletePatient(caseId: string): Promise<void> {
  try {
    await request<{ ok: boolean }>(`/cases/${encodeURIComponent(caseId)}`, { method: "DELETE" });
  } catch (err) {
    if (isUnreachable(err)) return mockDeleteCase(caseId);
    throw err;
  }
}

/** One page of saved patients (contract: GET /patients), sorted as requested; with `asOf`
 *  (the shared clock's moment) the page is time-aware and the sort does not apply. */
export async function listPatients(
  params: { q?: string; limit?: number; offset?: number; sort?: PatientSort; asOf?: string } = {},
  signal?: AbortSignal,
): Promise<PatientList> {
  const query = new URLSearchParams();
  if (params.q?.trim()) query.set("q", params.q.trim());
  query.set("limit", String(params.limit ?? 20));
  query.set("offset", String(params.offset ?? 0));
  query.set("sort", params.sort ?? "recent");
  if (params.asOf) query.set("as_of", params.asOf);
  try {
    return await request<PatientList>(`/patients?${query.toString()}`, { signal });
  } catch (err) {
    if (isUnreachable(err)) return mockListPatients(params);
    throw err;
  }
}

export function getReviewQueue(
  params: { q: string; limit: number; offset: number; asOf?: string | null; rerank: boolean },
  signal: AbortSignal,
): Promise<ReviewPage> {
  const query = new URLSearchParams({
    q: params.q, limit: String(params.limit), offset: String(params.offset),
    rerank: String(params.rerank),
  });
  if (params.asOf) query.set("as_of", params.asOf);
  return request<ReviewPage>(`/review-queue?${query}`, { signal });
}

export function recordReview(caseId: string, action: ReviewAction, operator: string, reason: string, asOf: string | null,
  outcome?: { clinician_confirmed_mi: boolean | null; received_mi_attention: boolean | null }) {
  return request<{ ok: boolean }>(`/cases/${encodeURIComponent(caseId)}/review`, {
    method: "POST", body: JSON.stringify({ action, operator_label: operator, reason: reason || null, as_of: asOf, ...outcome }),
  });
}

export function getReviewHistory(caseId: string, asOf: string | null) {
  const suffix = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  return request<ReviewEvent[]>(`/cases/${encodeURIComponent(caseId)}/review-history${suffix}`);
}

export function getEvidenceOptions() {
  return request<{ labs: Record<string, string>; ecg: Record<string, string[]> }>("/review-evidence/options");
}

export function saveReviewedEvidence(caseId: string, evidence: ReviewedEvidence) {
  return request<{ ok: boolean }>(`/cases/${encodeURIComponent(caseId)}/reviewed-evidence`, {
    method: "POST", body: JSON.stringify(evidence),
  });
}

export function getScoreStatus(caseId: string, signal: AbortSignal) {
  return request<ScoreStatus>(`/cases/${encodeURIComponent(caseId)}/score-status`, { signal });
}

export async function getSimulationClock(): Promise<SimulationClock | null> {
  try {
    return await request<SimulationClock>("/simulation-clock");
  } catch (err) {
    if (isUnreachable(err)) return null;
    throw err;
  }
}

/** The cached narrow-vs-embedding flags for a patient, one per cutoff hour; empty when unavailable. */
export async function getFlags(caseId: string): Promise<ModelFlags[]> {
  try {
    return await request<ModelFlags[]>(`/cases/${encodeURIComponent(caseId)}/flags`);
  } catch (err) {
    if (isUnreachable(err) || (err instanceof ApiError && err.status === 404)) return [];
    throw err;
  }
}

/** Every stored model prediction for a patient, all models and cutoff hours (contract: GET /cases/{id}/predictions). */
export async function getPredictions(caseId: string): Promise<ModelPrediction[]> {
  try {
    return await request<ModelPrediction[]>(`/cases/${encodeURIComponent(caseId)}/predictions`);
  } catch (err) {
    if (isUnreachable(err)) return [];
    throw err;
  }
}

/**
 * The patient as of `hours` after presentation (contract: GET /cases/{id}/snapshot). Resolves to null when the
 * patient has no time-resolved record to scrub through (a 404) or the backend is unreachable, so the caller can
 * simply not offer the slider.
 */
export async function getSnapshot(caseId: string, hours?: number): Promise<Snapshot | null> {
  const query = hours === undefined ? "" : `?hours=${encodeURIComponent(String(hours))}`;
  try {
    return await request<Snapshot>(`/cases/${encodeURIComponent(caseId)}/snapshot${query}`);
  } catch (err) {
    if (isUnreachable(err) || (err instanceof ApiError && err.status === 404)) return null;
    throw err;
  }
}

export async function getSimulation(caseId: string, signal?: AbortSignal): Promise<Snapshot[]> {
  try {
    return await request<Snapshot[]>(`/cases/${encodeURIComponent(caseId)}/simulation`, { signal });
  } catch (err) {
    if (isUnreachable(err) || (err instanceof ApiError && err.status === 404)) return [];
    throw err;
  }
}

export async function transcribeAudio(
  file: Blob,
  language: string,
  filename: string,
  signal?: AbortSignal,
): Promise<TranscribeResponse> {
  const form = new FormData();
  // The filename matters: Cohere detects the container from its extension.
  form.append("file", file, filename);
  form.append("language", language);
  try {
    return await requestForm<TranscribeResponse>("/transcribe", form, signal);
  } catch (err) {
    if (isUnreachable(err)) return mockTranscribe();
    throw err;
  }
}

export async function parseTriageSheet(file: File): Promise<TriageDraft> {
  const form = new FormData();
  form.append("file", file);
  return requestForm<TriageDraft>("/triage-parse", form);
}

export function mapTriageSheet(text: string): Promise<TriageDraft> {
  return request<TriageDraft>("/triage-map", { method: "POST", body: JSON.stringify({ text }) });
}

export async function readImage(file: Blob, filename: string): Promise<VisionResponse> {
  const form = new FormData();
  // The filename matters: the server sniffs the container by magic bytes.
  form.append("file", file, filename);
  try {
    return await requestForm<VisionResponse>("/vision", form);
  } catch (err) {
    if (isUnreachable(err)) return mockVision();
    throw err;
  }
}

export async function getRisk(caseId: string): Promise<RiskAssessment> {
  try {
    return await request<RiskAssessment>(`/cases/${encodeURIComponent(caseId)}/risk`);
  } catch (err) {
    if (isUnreachable(err)) return mockGetRisk(caseId);
    throw err;
  }
}

export function getFactorOverview(caseId: string): Promise<FactorOverview> {
  return request<FactorOverview>(`/cases/${encodeURIComponent(caseId)}/factor-overview`);
}

/**
 * The one-line patient brief for the summary ticker: age, sex and the documented findings in natural prose,
 * written by the fast chat model and machine-checked against the factor taxonomy (contract: POST
 * /cases/{id}/brief). The offline mock builds the same shape deterministically from the documented factors.
 */
export async function getPatientBrief(caseId: string, signal?: AbortSignal, asOf?: string): Promise<PatientBrief> {
  const query = asOf ? `?as_of=${encodeURIComponent(asOf)}` : "";
  try {
    return await request<PatientBrief>(`/cases/${encodeURIComponent(caseId)}/brief${query}`, { method: "POST", signal });
  } catch (err) {
    if (isUnreachable(err) && !asOf) return mockBrief(caseId);
    throw err;
  }
}

/** The summary bar's one-sentence patient description — age, sex, admission reasons and the presenting
 * complaint as natural prose, written by the fast chat model, machine-checked and cached per inputs in
 * the patient database (contract: GET /cases/{id}/description). The offline mock builds the same shape
 * deterministically from the mock case's complaint.
 */
export async function getPatientDescription(caseId: string, signal?: AbortSignal): Promise<PatientDescription> {
  try {
    return await request<PatientDescription>(`/cases/${encodeURIComponent(caseId)}/description`, { signal });
  } catch (err) {
    if (isUnreachable(err)) return mockDescription(caseId);
    throw err;
  }
}

export async function getGuidance(caseId: string, signal?: AbortSignal): Promise<Guidance> {
  try {
    return await request<Guidance>(`/cases/${encodeURIComponent(caseId)}/guidance`, { signal });
  } catch (err) {
    if (isUnreachable(err)) return mockGuidance();
    throw err;
  }
}

/** Guideline-based next steps (contract: GET /cases/{id}/next-steps). */
export async function getNextSteps(caseId: string, signal?: AbortSignal): Promise<NextSteps> {
  try {
    return await request<NextSteps>(`/cases/${encodeURIComponent(caseId)}/next-steps`, { signal });
  } catch (err) {
    if (isUnreachable(err)) return mockNextSteps();
    throw err;
  }
}

/**
 * Batch clinical-content translation (contract: POST /translate).
 * `texts` is 1..50 non-empty strings; `target` is an ISO-639-1 code.
 * "en" is short-circuited server-side (translations come back unchanged).
 */
export async function translateTexts(
  texts: string[],
  target: string,
  signal?: AbortSignal,
): Promise<TranslateResponse> {
  try {
    return await request<TranslateResponse>("/translate", {
      method: "POST",
      signal,
      body: JSON.stringify({ texts, target_language: target }),
    });
  } catch (err) {
    if (isUnreachable(err)) return mockTranslate(texts);
    throw err;
  }
}

/**
 * Structured intake parsing (contract: POST /intake-parse): splits a pasted
 * or dictated admission note into intake fields (through family history) plus
 * the remaining free text. Unreachable backend → the text passes through as
 * remaining_text so nothing is lost; fields stay for manual entry.
 */
export async function parseIntakeNote(text: string): Promise<IntakeParseResult> {
  try {
    return await request<IntakeParseResult>("/intake-parse", {
      method: "POST",
      body: JSON.stringify({ text }),
    });
  } catch (err) {
    if (isUnreachable(err)) {
      mockActive = true;
      return {
        name: null,
        age: null,
        sex: null,
        reason: null,
        presenting_illness: null,
        medical_history: [],
        medications: [],
        allergies: null,
        social_history: null,
        family_history: null,
        remaining_text: text,
      };
    }
    throw err;
  }
}

/**
 * Structured follow-up parsing (contract: POST /entry-parse): history
 * sections plus vital signs, lab results and ECG findings from a pasted or
 * dictated note. Unreachable backend → text passes through as remaining_text.
 */
export async function parseEntryNote(text: string, signal?: AbortSignal): Promise<EntryParseResult> {
  try {
    return await request<EntryParseResult>("/entry-parse", {
      method: "POST",
      body: JSON.stringify({ text }),
      signal,
    });
  } catch (err) {
    if (!signal?.aborted && isUnreachable(err)) {
      mockActive = true;
      return {
        reason: null,
        presenting_illness: null,
        medical_history: [],
        medications: [],
        allergies: null,
        social_history: null,
        family_history: null,
        vitals: {
          blood_pressure: null,
          heart_rate: null,
          respiratory_rate: null,
          temperature: null,
          spo2: null,
        },
        lab_results: [],
        ecg_findings: null,
        physical_exam: null,
        imaging_findings: null,
        remaining_text: text,
      };
    }
    throw err;
  }
}

export async function checkHealth(): Promise<boolean> {
  try {
    const result = await request<{ ok: boolean }>("/health");
    return result.ok === true;
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------
// MOCK ADAPTER — in-file data so the UI runs without the backend
// ---------------------------------------------------------------------------
// Synthetic patient: 67-year-old male, former smoker with hypertension and a
// family history of early MI. The intake note below contains every verbatim
// factor quote, and the lipid panel lab entry is already on the timeline so
// the "profile that grows" concept is visible immediately.

let mockActive = false;
let mockCase: PatientCase | null = null;

/** Reports whether the most recent call fell back to the mock adapter. */
export function isMockAdapter(): boolean {
  return mockActive;
}

const MOCK_INTAKE_NOTE =
  "Patient is a 67-year-old male presenting for cardiovascular risk assessment. " +
  "Former smoker: smoked 1 pack per day for 20 years, quit 8 years ago. " +
  "Hypertension diagnosed in 2015, managed with lisinopril 10 mg daily. " +
  "Reports occasional exertional chest pressure relieved by rest. " +
  "Father suffered a myocardial infarction at age 58. " +
  "No known diabetes; no lipid panel on file. Walks 30 minutes most days.";

const MOCK_LAB_CONTENT =
  "Fasting lipid panel: total cholesterol 6.7 mmol/L, LDL 4.9 mmol/L, " +
  "HDL 0.9 mmol/L, triglycerides 2.1 mmol/L. Fasting glucose 5.6 mmol/L.";

const MOCK_TRANSCRIPT =
  "Patient is a 67-year-old male. Reports exertional chest pressure relieved by rest. " +
  "Blood pressure 140/90. Former smoker: one pack per day for 20 years, quit 8 years ago.";

function mockTranscribe(): TranscribeResponse {
  mockActive = true;
  return { text: MOCK_TRANSCRIPT };
}

/** Canned vision transcription of a photographed lab report: verbatim
 *  lab values (high-sensitivity troponin, lipid panel) the way the vision
 *  model would read them off the printout, ready for clinician review. */
const MOCK_VISION_TRANSCRIPT =
  "HIGH-SENSITIVITY TROPONIN I, serial: 12 ng/L at 09:40, 14 ng/L at 12:40 (reference < 20 ng/L; no significant delta). " +
  "FASTING LIPID PANEL: total cholesterol 6.7 mmol/L, LDL-C 4.9 mmol/L, HDL-C 0.9 mmol/L, triglycerides 2.1 mmol/L. " +
  "CREATININE 98 µmol/L, HbA1c 5.9%. Reported by Dr. L. Tremblay, Biochemistry, 2026-12-09.";

function mockVision(): VisionResponse {
  mockActive = true;
  return { text: MOCK_VISION_TRANSCRIPT };
}

function mockTranslate(texts: string[]): TranslateResponse {
  mockActive = true;
  // Translation is presentation-only; the mock passes texts through unchanged.
  return { translations: texts, model: "mock" };
}

function mockFactors(updatedAt: string): RiskFactor[] {
  return [
    {
      key: "smoking",
      label: "Former smoker",
      present: true,
      value: "20 pack-years, quit 8 years ago",
      quote: "Former smoker: smoked 1 pack per day for 20 years, quit 8 years ago.",
      updated_at: updatedAt,
    },
    {
      key: "hypertension",
      label: "Hypertension",
      present: true,
      value: "Diagnosed 2015, on lisinopril",
      quote: "Hypertension diagnosed in 2015, managed with lisinopril 10 mg daily.",
      updated_at: updatedAt,
    },
    {
      key: "family_history",
      label: "Family history of early MI",
      present: true,
      value: "Father, MI at 58",
      quote: "Father suffered a myocardial infarction at age 58.",
      updated_at: updatedAt,
    },
    {
      key: "cholesterol",
      label: "Elevated LDL cholesterol",
      present: true,
      value: "LDL 4.9 mmol/L",
      quote: "Fasting lipid panel: total cholesterol 6.7 mmol/L, LDL 4.9 mmol/L, HDL 0.9 mmol/L, triglycerides 2.1 mmol/L.",
      updated_at: updatedAt,
    },
    {
      key: "diabetes",
      label: "Diabetes",
      present: false,
      value: null,
      quote: null,
      updated_at: updatedAt,
    },
  ];
}

function mockRisk(assessedAt: string): RiskAssessment {
  const drivers: Driver[] = [
    { feature: "age", contribution: 1.24, value: 67 },
    { feature: "smoking", contribution: 0.71, value: true },
    { feature: "hypertension", contribution: 0.55, value: true },
    { feature: "family_history_mi", contribution: 0.41, value: true },
    { feature: "ldl_cholesterol", contribution: 0.38, value: 4.9 },
    { feature: "diabetes", contribution: 0.03, value: null },
  ].sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution));
  return {
    score: 0.42,
    ci_lower: 0.28,
    ci_upper: 0.58,
    drivers,
    imputed_fields: ["diabetes", "systolic_bp", "physical_activity"],
    model: "mock",
    assessed_at: assessedAt,
  };
}

function buildMockCase(profile: PatientProfile): PatientCase {
  const intakeAt = "2026-12-08T09:15:00Z";
  const labAt = "2026-12-09T14:30:00Z";
  const entries: Entry[] = [
    {
      entry_id: "mock-entry-intake",
      type: "intake",
      title: "Initial intake",
      content: MOCK_INTAKE_NOTE,
      created_at: intakeAt,
      language: "en",
    },
    {
      entry_id: "mock-entry-lab",
      type: "lab",
      title: "Fasting lipid panel",
      content: MOCK_LAB_CONTENT,
      created_at: labAt,
      language: "en",
    },
  ];
  return {
    case_id: "mock-case-7f3a2b",
    profile,
    risk_factors: mockFactors(labAt),
    entries,
    risk: mockRisk(labAt),
  };
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function mockCreateCase(body: CreateCaseRequest): PatientCase {
  mockActive = true;
  // The synthetic patient is the template; honor any profile fields the user
  // actually submitted. The synthetic intake note is kept (not the submitted
  // text) so the canned factor quotes keep matching their provenance source.
  const base = buildMockCase({
    name: body.name?.trim() || "Robert Marchand",
    age: typeof body.age === "number" ? body.age : 67,
    sex: body.sex ?? "male",
  });
  mockCase = base;
  return clone(base);
}

function mockGetCase(caseId: string): PatientCase {
  mockActive = true;
  if (!mockCase || mockCase.case_id !== caseId) {
    throw new ApiError(404, `Unknown case ${caseId} (backend unreachable, mock case not found)`);
  }
  return clone(mockCase);
}

function mockAddEntry(caseId: string, body: AddEntryRequest): PatientCase {
  mockActive = true;
  if (!mockCase || mockCase.case_id !== caseId) {
    throw new ApiError(404, `Unknown case ${caseId} (backend unreachable, mock case not found)`);
  }
  const now = new Date().toISOString();
  const entry: Entry = {
    entry_id: `mock-entry-${mockCase.entries.length}`,
    type: body.type,
    title: body.title,
    content: body.content,
    created_at: now,
    language: "en",
  };
  mockCase.entries = [...mockCase.entries, entry];
  // Re-assessment: the mock scorer's number is unchanged, but the assessment
  // timestamp moves so the refresh is visible in the risk panel.
  mockCase.risk = { ...mockRisk(now) };
  return clone(mockCase);
}

function mockDeleteCase(caseId: string): void {
  mockActive = true;
  // The mock list shows only this session's mock case; deleting anything else
  // is a no-op (the row could not have come from the mock adapter).
  if (mockCase?.case_id === caseId) mockCase = null;
}

function mockListPatients(params: {
  q?: string;
  limit?: number;
  offset?: number;
  sort?: PatientSort;
}): PatientList {
  mockActive = true;
  // Only the patient created in this session exists in mock mode.
  const summaries: PatientSummary[] = mockCase
    ? [
        {
          case_id: mockCase.case_id,
          name: mockCase.profile.name,
          age: mockCase.profile.age,
          sex: mockCase.profile.sex,
          source: "app",
          source_ref: null,
          hospital_num: 1, // single-hospital system, matching the backend's HOSPITAL_NUM
          summary: mockCase.entries[0]?.content.slice(0, 140) ?? null,
          risks: mockCase.risk ? [{ model: mockCase.risk.model, score: mockCase.risk.score }] : [],
          // Alerts fire right after an assessment, so the latest assessment's
          // time is the plausible alerted_at — it makes the bell visible in mock mode.
          alerted_at: mockCase.risk?.assessed_at ?? null,
          created_at: mockCase.entries[0]?.created_at ?? new Date().toISOString(),
          updated_at: mockCase.risk?.assessed_at ?? new Date().toISOString(),
        },
      ]
    : [];
  const needle = params.q?.trim().toLowerCase() ?? "";
  const matches = summaries.filter((p) =>
    needle === "" ? true : `${p.name ?? ""} ${p.summary ?? ""}`.toLowerCase().includes(needle),
  );
  const offset = params.offset ?? 0;
  const limit = params.limit ?? 20;
  return { items: matches.slice(offset, offset + limit), total: matches.length, limit, offset };
}

function mockGetRisk(caseId: string): RiskAssessment {
  const patientCase = mockGetCase(caseId);
  if (!patientCase.risk) {
    throw new ApiError(404, `No risk assessment yet for case ${caseId}`);
  }
  return patientCase.risk;
}

/** Deterministic stand-in for the Cohere brief, built exactly like the real one: age, sex and the documented
 *  findings (their recorded values), never anything else. */
function mockBrief(caseId: string): PatientBrief {
  const patientCase = mockGetCase(caseId); // unknown ids 404, like the real endpoint
  mockActive = true;
  const { age, sex } = patientCase.profile;
  const findings = patientCase.risk_factors
    .filter((factor) => factor.present && factor.key !== "age_over_65")
    .map((factor) => factor.value ?? factor.label);
  const noun = sex === "female" ? "woman" : sex === "male" ? "man" : "patient";
  const opening = age !== null ? `${age}-year-old ${noun}` : noun;
  return { text: findings.length > 0 ? `${opening} with ${findings.join("; ")}.` : `${opening}.` };
}

/** Deterministic stand-in for the Cohere description, built exactly like the real one: age, sex and the
 *  complaint on the mock case, never anything else. */
function mockDescription(caseId: string): PatientDescription {
  const patientCase = mockGetCase(caseId); // unknown ids 404, like the real endpoint
  mockActive = true;
  const { age, sex } = patientCase.profile;
  const noun = sex === "female" ? "woman" : sex === "male" ? "man" : "patient";
  const opening = age !== null ? `${age}-year-old ${noun}` : noun;
  const complaint = patientCase.presenting_complaint?.trim();
  return { text: complaint ? `${opening} presenting with ${complaint}.` : `${opening}.` };
}

/** Canned guideline context for the mock case's present factors: smoking
 *  cessation and lipid targets, with the [1]/[2] markers the narrative
 *  contract requires. Quotes are plausible verbatim-looking excerpts. */
function mockGuidance(): Guidance {
  mockActive = true;
  const citations: Citation[] = [
    {
      factor_key: "smoking",
      quote:
        "All patients who smoke should be advised to quit and offered a comprehensive cessation intervention combining pharmacotherapy and behavioural support at every opportunity.",
      source: "mock-guidelines.md",
      section: "Secondary prevention",
      url: null,
    },
    {
      factor_key: "hyperlipidemia",
      quote:
        "Lipid-lowering therapy should be initiated and titrated to achieve guideline-recommended LDL cholesterol targets, with statin therapy as first-line treatment.",
      source: "mock-guidelines.md",
      section: "Secondary prevention",
      url: null,
    },
  ];
  return {
    narrative:
      "For a patient with a documented smoking history, guideline-based care advises complete tobacco cessation, with pharmacotherapy and behavioural support offered at every encounter [1]. " +
      "For the patient's hyperlipidemia, lipid-lowering therapy should be titrated to reach guideline-recommended LDL cholesterol targets, with statin therapy as first-line treatment [2].",
    citations,
    model: "mock",
  };
}

/** Canned next steps in the same shape the live endpoint returns; the amber
 *  "mock" stamp on the panel flags them as fixture data. */
function mockNextSteps(): NextSteps {
  mockActive = true;
  const steps: NextStep[] = [
    {
      id: "step-1",
      category: "medication",
      priority: "high",
      action: "Initiate moderate-intensity statin therapy",
      detail: "Titrate to reach the guideline-recommended LDL cholesterol target",
      rationale:
        "The patient's documented hyperlipidemia is addressed by first-line statin therapy in the secondary-prevention pathway.",
      factor_key: "hyperlipidemia",
      citation: {
        factor_key: "hyperlipidemia",
        quote: "Lipid-lowering therapy should be titrated to reach guideline-recommended LDL cholesterol targets.",
        source: "mock-guidelines.md",
        section: "Secondary prevention",
        url: null,
      },
    },
    {
      id: "step-2",
      category: "lifestyle",
      priority: "moderate",
      action: "Offer comprehensive tobacco cessation support at every encounter",
      detail: null,
      rationale:
        "Guideline care advises complete tobacco cessation for any patient with a documented smoking history.",
      factor_key: "smoking",
      citation: {
        factor_key: "smoking",
        quote: "All patients who smoke should be advised to quit and offered a comprehensive cessation intervention.",
        source: "mock-guidelines.md",
        section: "Secondary prevention",
        url: null,
      },
    },
    {
      id: "step-3",
      category: "follow_up",
      priority: "routine",
      action: "Schedule follow-up blood work at three months",
      detail: "HbA1c and a fasting lipid panel",
      rationale:
        "Routine follow-up testing keeps the documented risk factors on the clinician's radar between visits.",
      factor_key: "diabetes",
      citation: null,
    },
  ];
  return { steps, model: "mock" };
}

/** The patient's actual outcome, on request: true/false, or null when no label is available. */
export async function getOutcome(caseId: string): Promise<boolean | null> {
  try {
    return (await request<{ had_mi: boolean | null }>(`/cases/${encodeURIComponent(caseId)}/outcome`)).had_mi;
  } catch (err) {
    if (isUnreachable(err)) return null;
    throw err;
  }
}

export function retryScore(caseId: string) {
  return request<{ ok: boolean }>(`/cases/${encodeURIComponent(caseId)}/rescore`, { method: "POST" });
}
