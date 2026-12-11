/**
 * Punjabi UI dictionary.
 * Must match the English dictionary's shape (Dictionary = typeof en).
 */

import type { Dictionary } from "./en";

export const pa: Dictionary = {
  // --- App chrome (page header, error banner, mock badge) ---
  eyebrow: "ਦਿਲ ਸਬੰਧੀ ਜੋਖਮ",
  appTitle: "ਮਰੀਜ਼ ਪ੍ਰੋਫਾਈਲ ਅਤੇ ਜੋਖਮ ਐਕਸਪਲੋਰਰ",
  languageLabel: "ਭਾਸ਼ਾ",
  mockBadge: "ਬੈਕਐਂਡ ਪਹੁੰਚਯੋਗ ਨਹੀਂ — ਨਕਲੀ ਡਾਟਾ ਵਿਖਾਇਆ ਜਾ ਰਿਹਾ ਹੈ",
  mockBadgeTitle:
    "ਨਿਰਧਾਰਤ API ਅਧਾਰ ਉੱਤੇ ਬੈਕਐਂਡ ਨਹੀਂ ਮਿਲਿਆ, ਇਸ ਲਈ ਫ਼ਾਈਲ ਵਿਚਲਾ ਨਕਲੀ ਡਾਟਾ ਵਰਤਿਆ ਜਾ ਰਿਹਾ ਹੈ",
  dismiss: "ਬੰਦ ਕਰੋ",
  resetForm: "ਰੀਸੈੱਟ",
  noRiskYet: "ਹਾਲੇ ਤੱਕ ਕੋਈ ਜੋਖਮ ਮੁਲਾਂਕਣ ਨਹੀਂ ਹੋਇਆ।",
  newPatient: "ਨਵਾਂ ਮਰੀਜ਼",
  newPatientConfirm: "ਨਵਾਂ ਮਰੀਜ਼ ਸ਼ੁਰੂ ਕਰੀਏ? ਮੌਜੂਦਾ ਪ੍ਰੋਫਾਈਲ ਮਿਟਾ ਦਿੱਤੀ ਜਾਵੇਗੀ।",
  loadingProfile: "ਲੋਡ ਹੋ ਰਿਆ ਹੈ…",

  // --- Error messages ---
  errorGeneric: "ਕੁਝ ਗ਼ਲਤ ਹੋ ਗਿਆ। ਕਿਰਪਾ ਕਰਕੇ ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
  error404: "ਅਗਿਆਤ ਕੇਸ।",
  error422: "ਭੇਜੀ ਗਈ ਜਾਣਕਾਰੀ ਅਵੈਧ ਸੀ।",
  error413: "ਆਡੀਓ ਫ਼ਾਈਲ ਬਹੁਤ ਵੱਡੀ ਹੈ (ਹੱਦ 25 MB)।",
  error502: "ਅਪਸਟ੍ਰੀਮ ਸੇਵਾ ਅਸਫ਼ਲ ਰਹੀ। ਕਿਰਪਾ ਕਰਕੇ ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
  error503: "ਸੇਵਾ ਦਰ-ਸੀਮਿਤ ਹੈ। ਕਿਰਪਾ ਕਰਕੇ ਥੋੜ੍ਹੀ ਦੇਰ ਬਾਅਦ ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
  errorUnreachable: "ਬੈਕਐਂਡ ਨਾਲ ਸੰਪਰਕ ਨਹੀਂ ਹੋ ਸਕਿਆ।",

  // --- Patient sidebar (search, navigation) ---
  menuLabel: "ਮੀਨੂ",
  patientsTitle: "ਮਰੀਜ਼",
  searchLabel: "ਮਰੀਜ਼ ਲੱਭੋ",
  searchPlaceholder: "ਨਾਮ, ਆਈਡੀ, ਸ਼ਿਕਾਇਤ ਜਾਂ ਕਾਰਨ ਨਾਲ ਲੱਭੋ…",
  patientCount: (total: number) => `${total} ਮਰੀਜ਼`,
  patientRange: (from: number, to: number, total: number) => `${total} ਵਿੱਚੋਂ ${from}–${to}`,
  previousPage: "ਪਿਛਲਾ",
  nextPage: "ਅਗਲਾ",
  noPatientsFound: "ਤੁਹਾਡੀ ਖੋਜ ਨਾਲ ਕੋਈ ਮਰੀਜ਼ ਮੇਲ ਨਹੀਂ ਖਾਂਦਾ।",
  noPatientsYet: "ਹਾਲੇ ਕੋਈ ਸੰਭਾਲਿਆ ਮਰੀਜ਼ ਨਹੀਂ ਹੈ। ਸ਼ੁਰੂ ਕਰਨ ਲਈ ਨਵਾਂ ਮਰੀਜ਼ ਸ਼ਾਮਲ ਕਰੋ।",
  loadingPatients: "ਮਰੀਜ਼ ਲੋਡ ਹੋ ਰਹੇ ਹਨ…",
  patientListError: "ਮਰੀਜ਼ਾਂ ਦੀ ਸੂਚੀ ਲੋਡ ਨਹੀਂ ਹੋ ਸਕੀ।",
  deletePatient: "ਮਰੀਜ਼ ਹਟਾਓ",
  deletePatientConfirm: (name: string) =>
    `${name} ਨੂੰ ਹਟਾਉਣਾ ਹੈ? ਉਹਨਾਂ ਦੀ ਪ੍ਰੋਫਾਈਲ, ਐਂਟਰੀਆਂ ਅਤੇ ਜੋਖਮ ਇਤਿਹਾਸ ਪੱਕੀ ਤਰ੍ਹਾਂ ਹਟ ਜਾਵੇਗਾ।`,
  deletePatientFailed: "ਮਰੀਜ਼ ਹਟਾਇਆ ਨਹੀਂ ਜਾ ਸਕਿਆ — ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
  openingPatient: "ਖੁੱਲ੍ਹ ਰਿਹਾ ਹੈ…",
  hospitalLabel: (n: number) => `ਹਸਪਤਾਲ ${n}`,
  riskShort: (percent: string) => `ਜੋਖਮ ${percent}`,
  syntheticBadge: "ਸਿੰਥੈਟਿਕ",
  switchMockConfirm:
    "ਮਰੀਜ਼ ਬਦਲੋ? ਖੁੱਲ੍ਹੀ ਪ੍ਰੋਫਾਈਲ ਸਿਰਫ਼ ਇਸ ਬਰਾਊਜ਼ਰ ਵਿੱਚ ਮੌਜੂਦ ਹੈ ਅਤੇ ਖੁੱਸ ਜਾਵੇਗੀ।",

  // --- Intake form ---
  intakeHeading: "ਨਵਾਂ ਮਰੀਜ਼",
  intakeIntro:
    "ਮਰੀਜ਼ ਦੀ ਜਾਣਕਾਰੀ ਭਰੋ, ਜਾਂ ਪੂਰਾ ਦਾਖਲਾ ਨੋਟ ਪੇਸਟ ਕਰੋ — ਸਬੰਧਤ ਖੇਤਰ ਆਪਣੇ ਆਪ ਭਰ ਜਾਣਗੇ।",
  nameLabel: "ਨਾਮ",
  ageLabel: "ਉਮਰ",
  sexLabel: "ਲਿੰਗ",
  optional: "ਵਿਕਲਪਿਕ",
  male: "ਪੁਰਸ਼",
  female: "ਔਰਤ",
  reasonLabel: "ਭਰਤੀ ਦਾ ਕਾਰਨ",
  hpiLabel: "ਮੌਜੂਦਾ ਬਿਮਾਰੀ ਦਾ ਇਤਿਹਾਸ",
  pmhLabel: "ਪੁਰਾਣੀਆਂ ਬਿਮਾਰੀਆਂ (ਹਰ ਲਾਈਨ ਇੱਕ)",
  medsLabel: "ਘਰੇਲੂ ਦਵਾਵਾਂ (ਹਰ ਲਾਈਨ ਇੱਕ)",
  allergiesLabel: "ਐਲਰਜੀ",
  socialLabel: "ਸਮਾਜਿਕ ਇਤਿਹਾਸ",
  familyLabel: "ਪਰਿਵਾਰਕ ਇਤਿਹਾਸ",
  intakeNoteLabel: "ਹੋਰ ਵੇਰਵੇ (ਵਾਇਟਲਸ, ਲੈਬ, ECG…)",
  intakeNotePlaceholder:
    "ਪੂਰਾ ਦਾਖਲਾ ਨੋਟ ਇੱਥੇ ਪੇਸਟ ਕਰੋ — ਖੇਤਰ ਆਪਣੇ ਆਪ ਭਰਦੇ ਹਨ; ਵਾਇਟਲਸ, ਲੈਬ ਅਤੇ ECG ਇਸੇ ਬਾਕਸ ਵਿੱਚ ਰਹਿਣਗੇ।",
  extractBusy: "ਵੇਰਵੇ ਕੱਢੇ ਜਾ ਰਹੇ ਹਨ…",
  extractFailed: "ਨੋਟ ਤੋਂ ਆਪਣੇ ਆਪ ਭਰਨਾ ਨਹੀਂ ਹੋ ਸਕਿਆ — ਖੇਤਰ ਖ਼ੁਦ ਭਰੋ।",
  createProfile: "ਮਰੀਜ਼ ਪ੍ਰੋਫਾਈਲ ਬਣਾਓ",
  creatingProfile: "ਪ੍ਰੋਫਾਈਲ ਬਣ ਰਹੀ ਹੈ…",

  // --- Add-entry section ---
  addInfoTitle: "ਜਾਣਕਾਰੀ ਜੋੜੋ",
  addInfoIntro:
    "ਨਵੀਂ ਮੁਲਾਕਾਤ, ਲੈਬ ਜਾਂਚ ਜਾਂ ਨਿਦਾਨਕ ਜਾਂਚ ਸਮਾਂ-ਰੇਖਾ ਨੂੰ ਵਧਾਉਂਦੀ ਹੈ ਅਤੇ ਜੋਖਮ ਮੁਲਾਂਕਣ ਨੂੰ ਤਾਜ਼ਾ ਕਰਦੀ ਹੈ।",
  addInfoButton: "+ ਜਾਣਕਾਰੀ ਜੋੜੋ",
  typeLabel: "ਕਿਸਮ",
  titleLabel: "ਸਿਰਲੇਖ",
  titlePlaceholder: "ਜਿਵੇਂ ਕਾਰਡੀਓਲੋਜੀ ਫ਼ਾਲੋ-ਅੱਪ",
  dictateLabel: "ਨੋਟ ਬੋਲ ਕੇ ਲਿਖੋ",
  dictationLanguageTitle: "ਬੋਲਣ ਦੀ ਭਾਸ਼ਾ",
  recordingLabel: (time: string) => `ਰਿਕਾਰਡਿੰਗ · ${time}`,
  stop: "■ ਰੋਕੋ",
  record: "ਰਿਕਾਰਡ ਕਰੋ",
  uploadAudio: "ਜਾਂ ਆਡੀਓ ਅੱਪਲੋਡ ਕਰੋ",
  dictationHint:
    "ਨੋਟ ਰਿਕਾਰਡ ਕਰੋ ਜਾਂ ਅੱਪਲੋਡ ਕਰੋ — ਟਰਾਂਸਕ੍ਰਿਪਟ ਸਮੀਖਿਆ ਲਈ ਹੇਠਾਂ ਖੇਤਰ ਵਿੱਚ ਭਰ ਜਾਵੇਗਾ।",
  transcribe: "ਟਰਾਂਸਕ੍ਰਾਈਬ ਕਰੋ",
  transcribing: "ਟਰਾਂਸਕ੍ਰਾਈਬ ਹੋ ਰਿਹਾ ਹੈ…",
  dictationReset: "ਰੀਸੈੱਟ",
  vitalsLabel: "ਵਾਇਟਲ ਸੰਕੇਤ",
  bpLabel: "ਖ਼ੂਨ ਦਾ ਦਬਾਓ",
  hrLabel: "ਦਿਲ ਦੀ ਗਤੀ",
  rrLabel: "ਸਾਹ ਦੀ ਦਰ",
  tempLabel: "ਤਾਪਮਾਨ",
  spo2Label: "SpO₂",
  labsLabel: "ਲੈਬ ਨਤੀਜੇ (ਹਰ ਲਾਈਨ ਇੱਕ)",
  ecgLabel: "ECG ਨਤੀਜੇ",
  photoReset: "ਰੀਸੈੱਟ",
  attachPhoto: "ਫ਼ੋਟੋ ਜੋੜੋ",
  photoHint:
    "ਈ.ਸੀ.ਜੀ. ਪ੍ਰਿੰਟ ਜਾਂ ਲੈਬ ਰਿਪੋਰਟ ਦੀ ਫ਼ੋਟੋ ਜੋੜੋ ਜਾਂ ਲੈ ਲੋ — ਟਰਾਂਸਕ੍ਰਿਪਟ ਸਮੀਖਿਆ ਲਈ ਹੇਠਾਂ ਖੇਤਰ ਵਿੱਚ ਭਰ ਜਾਵੇਗਾ।",
  readImage: "ਤਸਵੀਰ ਪੜ੍ਹੋ",
  readingImage: "ਤਸਵੀਰ ਪੜ੍ਹੀ ਜਾ ਰਹੀ ਹੈ…",
  photoAlt: "ਜੋੜੀ ਗਈ ਫ਼ੋਟੋ ਦੀ ਝਲਕ",
  contentLabel: "ਸਮੱਗਰੀ",
  contentPlaceholder: "ਨੋਟ ਦਾ ਪਾਠ — ਨਤੀਜੇ, ਨਿਰੀਖਣ, ਤਸੱਲੀਆਂ…",
  addToProfile: "ਪ੍ਰੋਫਾਈਲ ਵਿੱਚ ਜੋੜੋ",
  adding: "ਜੁੜ ਰਿਹਾ ਹੈ…",
  cancel: "ਰੱਦ ਕਰੋ",

  // --- Dictation errors ---
  errorAudioProcess:
    "ਇਹ ਆਡੀਓ ਪ੍ਰੋਸੈੱਸ ਨਹੀਂ ਹੋ ਸਕਿਆ — WAV, MP3, OGG ਜਾਂ FLAC ਫ਼ਾਈਲ ਵਰਤੋ।",
  errorRecordingUnsupported:
    "ਇਸ ਬਰਾਊਜ਼ਰ ਵਿੱਚ ਆਡੀਓ ਰਿਕਾਰਡਿੰਗ ਸਮਰਥਿਤ ਨਹੀਂ ਹੈ — ਇਸ ਦੀ ਬਜਾਏ ਫ਼ਾਈਲ ਅੱਪਲੋਡ ਕਰੋ।",
  errorNoAudioCaptured: "ਕੋਈ ਆਡੀਓ ਰਿਕਾਰਡ ਨਹੀਂ ਹੋਇਆ — ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
  errorMicDenied:
    "ਮਾਈਕ੍ਰੋਫੋਨ ਦੀ ਪਹੁੰਚ ਠੁਕਰਾ ਦਿੱਤੀ ਗਈ — ਮਾਈਕ ਦੀ ਇਜਾਜ਼ਤ ਦਿਓ ਜਾਂ ਇਸ ਦੀ ਬਜਾਏ ਫ਼ਾਈਲ ਅੱਪਲੋਡ ਕਰੋ।",
  errorMicUnavailable: "ਮਾਈਕ੍ਰੋਫੋਨ ਤੱਕ ਪਹੁੰਚ ਨਹੀਂ ਹੋ ਸਕੀ — ਇਸ ਦੀ ਬਜਾਏ ਫ਼ਾਈਲ ਅੱਪਲੋਡ ਕਰੋ।",
  errorEmptyTranscript: "ਟਰਾਂਸਕ੍ਰਿਪਸ਼ਨ ਖਾਲੀ ਆਇਆ — ਦੁਬਾਰਾ ਰਿਕਾਰਡ ਕਰੋ।",
  errorTranscribeFailed: "ਟਰਾਂਸਕ੍ਰਿਪਸ਼ਨ ਅਸਫ਼ਲ ਰਿਹਾ। ਕਿਰਪਾ ਕਰਕੇ ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",

  // --- Photo intake errors ---
  errorImageProcess:
    "ਇਹ ਤਸਵੀਰ ਪ੍ਰੋਸੈੱਸ ਨਹੀਂ ਹੋ ਸਕੀ — PNG, JPEG, WebP ਜਾਂ GIF ਫ਼ਾਈਲ ਵਰਤੋ।",
  errorVisionFailed: "ਤਸਵੀਰ ਪੜ੍ਹਨਾ ਅਸਫ਼ਲ ਰਿਹਾ। ਕਿਰਪਾ ਕਰਕੇ ਦੁਬਾਰਾ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",

  // --- Patient header ---
  unnamedPatient: "ਬੇਨਾਮ ਮਰੀਜ਼",
  ageYears: (age: number) => `${age} ਸਾਲ`,
  ageSexUnknown: "ਉਮਰ ਅਤੇ ਲਿੰਗ ਅਗਿਆਤ",

  // --- Risk factor panel ---
  riskFactorsTitle: "ਜੋਖਮ ਕਾਰਕ",
  riskFactorCount: (present: number, absent: number) =>
    `${present} ਮੌਜੂਦ · ${absent} ਨਹੀਂ ਮਿਲੇ`,
  absentFactorTitle: "ਮਰੀਜ਼ ਦੀ ਜਾਣਕਾਰੀ ਵਿੱਚ ਇਸ ਕਾਰਕ ਦਾ ਕੋਈ ਸਬੂਤ ਨਹੀਂ ਮਿਲਿਆ",
  verbatimEvidence: "ਮਰੀਜ਼ ਦੇ ਨੋਟਾਂ ਤੋਂ ਕੱਢਿਆ ਗਿਆ ਅਸਲ ਸ਼ਬਦਾਂ ਵਿੱਚ ਸਬੂਤ",

  // --- Risk panel ---
  riskTitle: "ਜੋਖਮ ਮੁਲਾਂਕਣ",
  assessedAt: (time: string) => `ਮੁਲਾਂਕਣ: ${time}`,
  predictedProbability: "ਅਨੁਮਾਨਿਤ ਤੀਵਰ ਮਾਇਓਕਾਰਡੀਅਲ ਇਨਫਾਰਕਟ ਸੰਭਾਵਨਾ",
  pointEstimate: (percent: string) => `ਬਿੰਦੂ ਅਨੁਮਾਨ ${percent}`,
  ciCaption: (lower: string, upper: string) =>
    `95% ਭਰੋਸਾ ਅੰਤਰਾਲ ${lower}–${upper} · ਬਿੰਦੂ ਅਨੁਮਾਨ ਚਿੰਨ੍ਹਿਤ`,
  mockModelBadge: "ਨਕਲੀ ਮਾਡਲ",
  mockModelTitle: "ਜੋਖਮ ਆਰਜ਼ੀ ਨਕਲੀ ਸਕੋਰਰ ਤੋਂ ਆ ਰਿਹਾ ਹੈ; ਅਸਲੀ ਮਾਡਲ ਬਾਅਦ ਵਿੱਚ ਆਵੇਗਾ",
  modelTitle: (model: string) => `ਮਾਡਲ: ${model}`,
  topDrivers: "ਮੁੱਖ ਯੋਗਦਾਨਕਰਤਾ",
  unknownValue: "ਅਗਿਆਤ",
  yesValue: "ਹਾਂ",
  noValue: "ਨਹੀਂ",
  driversCaption: "ਚਿੰਨ੍ਹਿਤ ਲੌਗ-ਔਡਸ ਯੋਗਦਾਨ · ਧਨਾਤਮਕ ਮੁੱਲ ਜੋਖਮ ਵਧਾਉਂਦਾ ਹੈ",
  driversCaptionPoints: "ਪ੍ਰਤੀਸ਼ਤ ਅੰਕਾਂ ਵਿੱਚ ਚਿੰਨ੍ਹਿਤ ਯੋਗਦਾਨ · ਧਨਾਤਮਕ ਮੁੱਲ ਜੋਖਮ ਵਧਾਉਂਦਾ ਹੈ",
  noIntervalCaption: "ਇਹ ਮਾਡਲ ਸਿਰਫ਼ ਇੱਕ ਬਿੰਦੂ ਅੰਦਾਜ਼ਾ ਦਿੰਦਾ ਹੈ (ਕੋਈ ਭਰੋਸਾ ਅੰਤਰਾਲ ਨਹੀਂ)।",
  baselineFootnote: (hours: string, baseline: number, ours: number) => {
    const gap = Math.round(Math.abs(ours - baseline) * 10) / 10; // under 2 points is within sampling noise
    const verdict =
      gap < 2
        ? "ਲਗਭਗ ਇੱਕੋ ਜਿਹਾ"
        : ours > baseline
          ? `ਸਾਡਾ ਮਾਡਲ ${gap} ਅੰਕ ਵੱਧ ਫੜਦਾ ਹੈ`
          : `ਆਧਾਰ ਮਾਡਲ ${gap} ਅੰਕ ਵੱਧ ਫੜਦਾ ਹੈ`;
    return `ਮਾਸਕਿੰਗ ਤੋਂ ਬਿਨਾਂ ਸਿਖਲਾਈ ਵਾਲਾ ਆਧਾਰ ਮਾਡਲ: ${hours} ਘੰਟੇ ਤੇ ਆਪਣੇ ਚੋਟੀ ਦੇ 10% ਵਿੱਚ ${baseline}% ਦਿਲ ਦੇ ਦੌਰੇ ਫੜਦਾ ਹੈ। ਐਮਬੈਡਿੰਗ ਮਾਡਲ: ${ours}% (${verdict})।`;
  },
  baselineFootnoteTitle:
    "ਇਹ ਪੂਰੇ ਸਮੂਹ ਦਾ ਅੰਕੜਾ ਹੈ, ਇਸ ਮਰੀਜ਼ ਦਾ ਨਹੀਂ। ਮਾਸਕਿੰਗ ਮਾਡਲ ਨੂੰ ਅੰਸ਼ਕ ਤੌਰ ਤੇ ਛੁਪੇ ਰਿਕਾਰਡਾਂ ਤੇ ਸਿਖਲਾਈ ਦਿੰਦੀ ਹੈ ਤਾਂ ਜੋ ਨਤੀਜੇ ਆਉਣ ਤੋਂ ਪਹਿਲਾਂ ਵੀ ਇਹ ਕੰਮ ਕਰੇ।",
  imputedNote: (count: number) =>
    `${count} ਅਗਿਆਤ ${
      count === 1 ? "ਇਨਪੁੱਟ" : "ਇਨਪੁੱਟ"
    } ਉੱਤੇ ਅਧਾਰਿਤ (ਅੰਤਰਾਲ ਚੌੜਾ ਕਰਦਾ ਹੈ):`,

  // --- Guidance panel (guideline context card) ---
  guidanceTitle: "ਗਾਈਡਲਾਈਨ ਪ੍ਰਸੰਗ",
  guidanceSubtitle:
    "ਪ੍ਰਾਪਤ ਗਾਈਡਲਾਈਨ ਅੰਸ਼ ਦਰਜ ਕਾਰਕਾਂ ਬਾਰੇ ਕੀ ਕਹਿੰਦੇ ਹਨ — ਇਹ ਜੋਖਮ ਅਨੁਮਾਨ ਨਹੀਂ ਹੈ",
  guidanceLoading: "ਗਾਈਡਲਾਈਨ ਪ੍ਰਸੰਗ ਪ੍ਰਾਪਤ ਕੀਤਾ ਜਾ ਰਿਹਾ ਹੈ…",
  guidanceError: "ਗਾਈਡਲਾਈਨ ਪ੍ਰਸੰਗ ਇਸ ਸਮੇਂ ਉਪਲਬਧ ਨਹੀਂ ਹੈ।",
  guidanceEmpty: "ਦਰਜ ਕਾਰਕਾਂ ਨਾਲ ਮੇਲ ਖਾਂਦਾ ਕੋਈ ਗਾਈਡਲਾਈਨ ਅੰਸ਼ ਨਹੀਂ ਮਿਲਿਆ।",
  guidanceCitations: "ਸਹਾਇਕ ਗਾਈਡਲਾਈਨ ਅੰਸ਼",
  guidanceCitationNote: "ਗਾਈਡਲਾਈਨ ਕੋਰਪਸ ਤੋਂ ਅਸਲ ਸ਼ਬਦਾਂ ਵਿੱਚ · ਮਸ਼ੀਨ-ਪ੍ਰਮਾਣਿਤ",
  guidanceModelTitle: (model: string) => `ਪ੍ਰਸੰਗ ਮਾਡਲ: ${model}`,

  // --- Timeline ---
  timelineTitle: "ਸਮਾਂ-ਰੇਖਾ",
  timelineSubtitle: "ਸਭ ਤੋਂ ਪੁਰਾਣੀ ਪਹਿਲਾਂ — ਨਵੀਂ ਜਾਣਕਾਰੀ ਆਉਣ ਉੱਤੇ ਪ੍ਰੋਫਾਈਲ ਵਧਦੀ ਹੈ",
  entryLanguage: (name: string) => `ਨੋਟ ਦੀ ਭਾਸ਼ਾ: ${name}`,

  // --- Time scrubber (patient as of a moment after presentation) ---
  scrubTitle: (hour: string) => `ਘੰਟਾ ${hour} ਉੱਤੇ ਮਰੀਜ਼`,
  scrubSubtitle: "ਸਿਰਫ਼ ਉਹੀ ਜੋ ਇਸ ਪਲ ਤੱਕ ਪਤਾ ਸੀ — ਨਤੀਜਾ ਉਪਲਬਧ ਹੋਣ ਤੇ ਹੀ ਦਿਸਦਾ ਹੈ",
  scrubComplaint: "ਪੇਸ਼ ਕੀਤੀ ਸ਼ਿਕਾਇਤ",
  scrubReasons: "ਦਾਖਲੇ ਦਾ ਕਾਰਨ",
  scrubComorbidities: "ਸਹਿ-ਰੋਗ",
  scrubVitals: "ਜੀਵਨ-ਸੰਕੇਤ",
  scrubLabs: "ਪ੍ਰਯੋਗਸ਼ਾਲਾ ਨਤੀਜੇ",
  scrubEcg: "ਈਸੀਜੀ",
  scrubImaging: "ਇਮੇਜਿੰਗ ਆਰਡਰ",
  scrubNone: "ਹਾਲੇ ਤੱਕ ਕੁਝ ਦਰਜ ਨਹੀਂ",
  scrubNoneOnRecord: "ਰਿਕਾਰਡ ਵਿੱਚ ਕੋਈ ਨਹੀਂ",
  scrubPending: "ਨਤੀਜਾ ਉਡੀਕ ਵਿੱਚ",
  scrubPredictions: "ਇਸ ਪਲ ਉੱਤੇ ਮਾਡਲ ਦੇ ਅਨੁਮਾਨ",
  scrubModelFull: "ਸਾਰੇ ਸਬੂਤ",
  scrubModelNarrow: "ਈਸੀਜੀ ਅਤੇ ਟ੍ਰੋਪੋਨਿਨ ਤੋਂ ਬਿਨਾਂ",
  scrubBaseline: (value: string) => `ਸਬੂਤ-ਰਹਿਤ ਅਧਾਰ ਰੇਖਾ ${value}`,
  scrubTrend: "ਪਹਿਲੇ 6 ਘੰਟਿਆਂ ਵਿੱਚ ਅਨੁਮਾਨਿਤ ਸੰਭਾਵਨਾ",
  scrubLegendEcg: "ਈਸੀਜੀ",
  scrubLegendTroponin: "ਟ੍ਰੋਪੋਨਿਨ ਨਤੀਜਾ",
  scrubSliderLabel: "ਪੇਸ਼ਕਾਰੀ ਤੋਂ ਬਾਅਦ ਦਾ ਸਮਾਂ",
  scrubHour: (hour: string) => `ਘੰਟਾ ${hour}`,
  scrubPlay: "ਚਲਾਓ",
  scrubPause: "ਰੋਕੋ",
  scrubNow: "ਤਾਜ਼ਾ",
  scrubError: "ਇਸ ਪਲ ਦਾ ਮਰੀਜ਼ ਡੇਟਾ ਲੋਡ ਨਹੀਂ ਹੋ ਸਕਿਆ।",
  scrubLoading: "ਲੋਡ ਹੋ ਰਿਹਾ ਹੈ…",
  scrubRiskNote: (hour: string) => `ਘੰਟਾ ${hour} ਉੱਤੇ ਮਾਡਲ ਦਾ ਅਨੁਮਾਨ`,
};
