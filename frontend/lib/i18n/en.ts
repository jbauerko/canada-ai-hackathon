/**
 * English UI dictionary — the source of truth.
 *
 * Every user-facing string in the app lives here. Interpolated strings are
 * template functions so each locale can control word order and pluralization.
 *
 * `Dictionary = typeof en` is the contract: fr/hi/pa must implement the same
 * shape, so adding a key here makes missing translations a compile error.
 */

export const en = {
  // --- App chrome (page header, error banner, mock badge) ---
  eyebrow: "Cardiovascular Risk",
  appTitle: "Patient Profile & Risk Explorer",
  languageLabel: "Language",
  mockBadge: "Backend unreachable — showing mock data",
  mockBadgeTitle:
    "The backend at the configured API base was unreachable, so in-file mock data is being served",
  dismiss: "Dismiss",
  resetForm: "Reset",
  noRiskYet: "No risk assessment yet.",
  newPatient: "New patient",
  newPatientConfirm: "Start a new patient? The current profile will be cleared.",
  loadingProfile: "Loading…",

  // --- Error messages (messageFrom maps ApiError.status to these) ---
  errorGeneric: "Something went wrong. Please try again.",
  error404: "Unknown case.",
  error422: "The submitted information was invalid.",
  error413: "The audio file is too large (limit 25 MB).",
  error502: "The upstream service failed. Please try again.",
  error503: "The service is rate-limited. Please try again shortly.",
  errorUnreachable: "Could not reach the backend.",

  // --- Patient sidebar (search, navigation) ---
  menuLabel: "Menu",
  patientsTitle: "Patients",
  searchLabel: "Search patients",
  searchPlaceholder: "Search by name, ID, complaint or reason…",
  patientCount: (total: number) => `${total} ${total === 1 ? "patient" : "patients"}`,
  patientRange: (from: number, to: number, total: number) => `${from}–${to} of ${total}`,
  previousPage: "Previous",
  nextPage: "Next",
  noPatientsFound: "No patients match your search.",
  noPatientsYet: "No saved patients yet. Add a new patient to begin.",
  loadingPatients: "Loading patients…",
  patientListError: "Couldn't load the patient list.",
  deletePatient: "Delete patient",
  deletePatientConfirm: (name: string) =>
    `Delete ${name}? Their profile, entries and risk history will be permanently removed.`,
  deletePatientFailed: "Couldn't delete the patient — try again.",
  openingPatient: "Opening…",
  hospitalLabel: (n: number) => `Hospital ${n}`,
  riskShort: (percent: string) => `Risk ${percent}`,
  syntheticBadge: "Synthetic",
  switchMockConfirm:
    "Switch patients? The open profile exists only in this browser and will be lost.",

  // --- Intake form ---
  intakeHeading: "New patient",
  intakeIntro:
    "Fill the patient's details, or paste the admission note — matching fields fill in automatically.",
  nameLabel: "Name",
  ageLabel: "Age",
  sexLabel: "Sex",
  optional: "Optional",
  male: "Male",
  female: "Female",
  reasonLabel: "Reason for admission",
  hpiLabel: "History of presenting illness",
  pmhLabel: "Past medical history (one per line)",
  medsLabel: "Home medications (one per line)",
  allergiesLabel: "Allergies",
  socialLabel: "Social history",
  familyLabel: "Family history",
  intakeNoteLabel: "Other details (vitals, labs, ECG…)",
  intakeNotePlaceholder:
    "Paste the full admission note here — fields fill in automatically; vitals, labs and ECG stay in this box.",
  extractBusy: "Extracting details…",
  extractFailed: "Couldn't auto-fill from the note — enter the fields manually.",
  createProfile: "Create patient profile",
  creatingProfile: "Creating profile…",

  // --- Add-entry section ---
  addInfoTitle: "Add information",
  addInfoIntro: "A new visit, lab test, or diagnostic grows the timeline and refreshes the risk assessment.",
  addInfoButton: "+ Add information",
  typeLabel: "Type",
  titleLabel: "Title",
  titlePlaceholder: "e.g. Cardiology follow-up",
  dictateLabel: "Dictate note",
  dictationLanguageTitle: "Dictation language",
  recordingLabel: (time: string) => `Recording · ${time}`,
  stop: "■ Stop",
  record: "Record",
  uploadAudio: "or upload audio",
  dictationHint: "Record or upload a note — the transcript fills the field below for review.",
  transcribe: "Transcribe",
  transcribing: "Transcribing…",
  dictationReset: "Reset",
  vitalsLabel: "Vital signs",
  bpLabel: "Blood pressure",
  hrLabel: "Heart rate",
  rrLabel: "Respiratory rate",
  tempLabel: "Temperature",
  spo2Label: "SpO₂",
  labsLabel: "Lab results (one per line)",
  ecgLabel: "ECG findings",
  photoReset: "Reset",
  attachPhoto: "Attach photo",
  photoHint:
    "Attach or capture a photo of an ECG printout or lab report — the transcription fills the field below for review.",
  readImage: "Read image",
  readingImage: "Reading image…",
  photoAlt: "Preview of the attached photo",
  contentLabel: "Content",
  contentPlaceholder: "The note text — findings, results, observations…",
  addToProfile: "Add to profile",
  adding: "Adding…",
  cancel: "Cancel",

  // --- Dictation errors ---
  errorAudioProcess: "Couldn't process this audio — try a WAV, MP3, OGG or FLAC file.",
  errorRecordingUnsupported: "Audio recording isn't supported in this browser — upload a file instead.",
  errorNoAudioCaptured: "No audio was captured — try again.",
  errorMicDenied: "Microphone access was denied — allow the mic or upload a file instead.",
  errorMicUnavailable: "Couldn't access the microphone — upload a file instead.",
  errorEmptyTranscript: "The transcription came back empty — try re-recording.",
  errorTranscribeFailed: "Transcription failed. Please try again.",

  // --- Photo intake errors ---
  errorImageProcess: "Couldn't process this image — try a PNG, JPEG, WebP or GIF file.",
  errorVisionFailed: "Reading the image failed. Please try again.",

  // --- Patient header ---
  unnamedPatient: "Unnamed patient",
  ageYears: (age: number) => `${age} years`,
  ageSexUnknown: "Age and sex unknown",

  // --- Risk factor panel ---
  riskFactorsTitle: "Risk factors",
  riskFactorCount: (present: number, absent: number) =>
    `${present} present · ${absent} not found`,
  absentFactorTitle: "No evidence of this factor was found in the patient's information",
  verbatimEvidence: "Verbatim evidence extracted from the patient's notes",

  // --- Risk panel ---
  riskTitle: "Risk assessment",
  assessedAt: (time: string) => `Assessed ${time}`,
  predictedProbability: "predicted acute-MI probability",
  pointEstimate: (percent: string) => `Point estimate ${percent}`,
  ciCaption: (lower: string, upper: string) =>
    `95% confidence interval ${lower}–${upper} · point estimate marked`,
  mockModelBadge: "MOCK MODEL",
  mockModelTitle: "Risk comes from the placeholder mock scorer; the real model lands later",
  modelTitle: (model: string) => `Model: ${model}`,
  topDrivers: "Top drivers",
  unknownValue: "unknown",
  yesValue: "yes",
  noValue: "no",
  driversCaption: "Signed log-odds contributions · positive raises risk",
  driversCaptionPoints: "Signed contributions in percentage points · positive raises risk",
  noIntervalCaption: "This model gives a point estimate only (no confidence interval).",
  baselineFootnote: (hours: string, baseline: number, ours: number) => {
    const gap = Math.round(Math.abs(ours - baseline) * 10) / 10; // under 2 points is within sampling noise
    const verdict =
      gap < 2 ? "about the same" : ours > baseline ? `ours finds ${gap} points more` : `the baseline finds ${gap} points more`;
    return `Baseline trained without masking: finds ${baseline}% of MIs in its top 10% at ${hours} h. Embedding model: ${ours}% (${verdict}).`;
  },
  baselineFootnoteTitle:
    "A cohort-wide figure, not this patient's. Masking trains a model on partly hidden records so it still works before results arrive.",
  imputedNote: (count: number) =>
    `Based on ${count} unknown ${count === 1 ? "input" : "inputs"} (widens the interval):`,

  // --- Guidance panel (guideline context card) ---
  guidanceTitle: "Guideline context",
  guidanceSubtitle:
    "What the retrieved guideline passages say about the documented factors — not a risk estimate",
  guidanceLoading: "Retrieving guideline context…",
  guidanceError: "Guideline context is unavailable right now.",
  guidanceEmpty: "No guideline passages matched the documented factors.",
  guidanceCitations: "Supporting guideline excerpts",
  guidanceCitationNote: "Verbatim from the guideline corpus · machine-validated",
  guidanceModelTitle: (model: string) => `Context model: ${model}`,

  // --- Timeline ---
  timelineTitle: "Timeline",
  timelineSubtitle: "Oldest first — the profile grows as new information arrives",
  entryLanguage: (name: string) => `Note language: ${name}`,

  // --- Time scrubber (patient as of a moment after presentation) ---
  scrubTitle: (hour: string) => `Patient at hour ${hour}`,
  scrubSubtitle: "Only what was known at this moment — a result appears once it is available",
  scrubComplaint: "Presenting complaint",
  scrubReasons: "Admission reason",
  scrubComorbidities: "Comorbidities",
  scrubVitals: "Vitals",
  scrubLabs: "Laboratory results",
  scrubEcg: "ECG",
  scrubImaging: "Imaging orders",
  scrubNone: "Nothing recorded yet",
  scrubNoneOnRecord: "None on record",
  scrubPending: "result pending",
  scrubPredictions: "Model predictions at this moment",
  scrubModelFull: "All evidence",
  scrubModelNarrow: "Without ECG and troponin",
  scrubBaseline: (value: string) => `no-evidence baseline ${value}`,
  scrubTrend: "Predicted probability over the first 6 hours",
  scrubLegendEcg: "ECG",
  scrubLegendTroponin: "troponin result",
  scrubSliderLabel: "Time since presentation",
  scrubHour: (hour: string) => `Hour ${hour}`,
  scrubPlay: "Play",
  scrubPause: "Pause",
  scrubNow: "Latest",
  scrubError: "Could not load the patient at this moment.",
  scrubLoading: "Loading…",
  scrubRiskNote: (hour: string) => `Showing the model's prediction at hour ${hour}`,
};

export type Dictionary = typeof en;
export type DictionaryKey = keyof Dictionary;
