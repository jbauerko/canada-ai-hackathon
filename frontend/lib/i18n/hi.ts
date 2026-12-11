/**
 * Hindi UI dictionary.
 * Must match the English dictionary's shape (Dictionary = typeof en).
 */

import type { Dictionary } from "./en";

export const hi: Dictionary = {
  // --- App chrome (page header, error banner, mock badge) ---
  eyebrow: "हृदय-संबंधी जोखिम",
  appTitle: "रोगी प्रोफ़ाइल और जोखिम एक्सप्लोरर",
  languageLabel: "भाषा",
  mockBadge: "बैकएंड उपलब्ध नहीं — नकली डेटा दिखाया जा रहा है",
  mockBadgeTitle:
    "निर्धारित API बेस पर बैकएंड नहीं मिला, इसलिए फ़ाइल में मौजूद नकली डेटा उपयोग किया जा रहा है",
  dismiss: "बंद करें",
  resetForm: "रीसेट",
  noRiskYet: "अभी तक कोई जोखिम आकलन नहीं हुआ है।",
  newPatient: "नया मरीज़",
  newPatientConfirm: "नया मरीज़ शुरू करें? मौजूदा प्रोफ़ाइल हटा दी जाएगी।",
  loadingProfile: "लोड हो रहा है…",

  // --- Error messages ---
  errorGeneric: "कुछ ग़लत हो गया। कृपया पुनः प्रयास करें।",
  error404: "अज्ञात केस।",
  error422: "प्रस्तुत जानकारी अमान्य थी।",
  error413: "ऑडियो फ़ाइल बहुत बड़ी है (सीमा 25 MB)।",
  error502: "अपस्ट्रीम सेवा विफल रही। कृपया पुनः प्रयास करें।",
  error503: "सेवा दर-सीमित है। कृपया थोड़ी देर में पुनः प्रयास करें।",
  errorUnreachable: "बैकएंड से संपर्क नहीं हो सका।",

  // --- Patient sidebar (search, navigation) ---
  menuLabel: "मेनू",
  patientsTitle: "मरीज़",
  searchLabel: "मरीज़ खोजें",
  searchPlaceholder: "नाम, आईडी, शिकायत या कारण से खोजें…",
  patientCount: (total: number) => `${total} मरीज़`,
  patientRange: (from: number, to: number, total: number) => `${total} में से ${from}–${to}`,
  previousPage: "पिछला",
  nextPage: "अगला",
  noPatientsFound: "आपकी खोज से कोई मरीज़ मेल नहीं खाता।",
  noPatientsYet: "अभी कोई सहेजा गया मरीज़ नहीं है। शुरू करने के लिए नया मरीज़ जोड़ें।",
  loadingPatients: "मरीज़ लोड हो रहे हैं…",
  patientListError: "मरीज़ों की सूची लोड नहीं हो सकी।",
  deletePatient: "मरीज़ हटाएँ",
  deletePatientConfirm: (name: string) =>
    `${name} को हटाएँ? उनकी प्रोफ़ाइल, प्रविष्टियाँ और जोखिम इतिहास स्थायी रूप से हट जाएँगे।`,
  deletePatientFailed: "मरीज़ हटाया नहीं जा सका — फिर कोशिश करें।",
  openingPatient: "खुल रहा है…",
  hospitalLabel: (n: number) => `अस्पताल ${n}`,
  riskShort: (percent: string) => `जोखिम ${percent}`,
  syntheticBadge: "सिंथेटिक",
  switchMockConfirm:
    "मरीज़ बदलें? खुला प्रोफ़ाइल केवल इस ब्राउज़र में मौजूद है और खो जाएगा।",

  // --- Intake form ---
  intakeHeading: "नया रोगी",
  intakeIntro:
    "मरीज़ की जानकारी भरें, या पूरा प्रवेश नोट पेस्ट करें — संबंधित फ़ील्ड अपने आप भर जाएँगी।",
  nameLabel: "नाम",
  ageLabel: "आयु",
  sexLabel: "लिंग",
  optional: "वैकल्पिक",
  male: "पुरुष",
  female: "महिला",
  reasonLabel: "भर्ती का कारण",
  hpiLabel: "वर्तमान बीमारी का इतिहास",
  pmhLabel: "पिछली चिकित्सीय स्थितियाँ (प्रति पंक्ति एक)",
  medsLabel: "घरेलू दवाएँ (प्रति पंक्ति एक)",
  allergiesLabel: "एलर्जी",
  socialLabel: "सामाजिक इतिहास",
  familyLabel: "पारिवारिक इतिहास",
  intakeNoteLabel: "अन्य विवरण (वाइटल्स, लैब, ECG…)",
  intakeNotePlaceholder:
    "पूरा प्रवेश नोट यहाँ पेस्ट करें — फ़ील्ड अपने आप भरेंगी; वाइटल्स, लैब और ECG इसी बॉक्स में रहेंगे।",
  extractBusy: "विवरण निकाले जा रहे हैं…",
  extractFailed: "नोट से अपने आप भरना नहीं हो सका — फ़ील्ड स्वयं भरें।",
  createProfile: "रोगी प्रोफ़ाइल बनाएँ",
  creatingProfile: "प्रोफ़ाइल बनाई जा रही है…",

  // --- Add-entry section ---
  addInfoTitle: "जानकारी जोड़ें",
  addInfoIntro:
    "नई विज़िट, लैब जाँच या निदानात्मक जाँच समयरेखा बढ़ाती है और जोखिम आकलन को नई जानकारी देती है।",
  addInfoButton: "+ जानकारी जोड़ें",
  typeLabel: "प्रकार",
  titleLabel: "शीर्षक",
  titlePlaceholder: "जैसे कार्डियोलॉजी फ़ॉलो-अप",
  dictateLabel: "नोट बोलकर लिखें",
  dictationLanguageTitle: "बोलने की भाषा",
  recordingLabel: (time: string) => `रिकॉर्डिंग · ${time}`,
  stop: "■ रोकें",
  record: "रिकॉर्ड करें",
  uploadAudio: "या ऑडियो अपलोड करें",
  dictationHint:
    "नोट रिकॉर्ड करें या अपलोड करें — ट्रांसक्रिप्ट समीक्षा के लिए नीचे फ़ील्ड में भर जाएगा।",
  transcribe: "ट्रांसक्राइब करें",
  transcribing: "ट्रांसक्राइब हो रहा है…",
  dictationReset: "रीसेट",
  vitalsLabel: "वाइटल संकेत",
  bpLabel: "रक्तचाप",
  hrLabel: "हृदय गति",
  rrLabel: "श्वसन दर",
  tempLabel: "तापमान",
  spo2Label: "SpO₂",
  labsLabel: "लैब परिणाम (प्रति पंक्ति एक)",
  ecgLabel: "ECG निष्कर्ष",
  photoReset: "रीसेट",
  attachPhoto: "फ़ोटो जोड़ें",
  photoHint:
    "ईसीजी प्रिंट या लैब रिपोर्ट की फ़ोटो जोड़ें या लें — ट्रांसक्रिप्ट समीक्षा के लिए नीचे फ़ील्ड में भर जाएगा।",
  readImage: "छवि पढ़ें",
  readingImage: "छवि पढ़ी जा रही है…",
  photoAlt: "जोड़ी गई फ़ोटो का पूर्वावलोकन",
  contentLabel: "सामग्री",
  contentPlaceholder: "नोट का पाठ — निष्कर्ष, परिणाम, अवलोकन…",
  addToProfile: "प्रोफ़ाइल में जोड़ें",
  adding: "जोड़ा जा रहा है…",
  cancel: "रद्द करें",

  // --- Dictation errors ---
  errorAudioProcess:
    "यह ऑडियो प्रोसेस नहीं हो सका — WAV, MP3, OGG या FLAC फ़ाइल आज़माएँ।",
  errorRecordingUnsupported:
    "इस ब्राउज़र में ऑडियो रिकॉर्डिंग समर्थित नहीं है — इसके बजाय फ़ाइल अपलोड करें।",
  errorNoAudioCaptured: "कोई ऑडियो रिकॉर्ड नहीं हुआ — पुनः प्रयास करें।",
  errorMicDenied:
    "माइक्रोफ़ोन की पहुँच अस्वीकृत हुई — माइक की अनुमति दें या इसके बजाय फ़ाइल अपलोड करें।",
  errorMicUnavailable: "माइक्रोफ़ोन तक नहीं पहुँचा जा सका — इसके बजाय फ़ाइल अपलोड करें।",
  errorEmptyTranscript: "ट्रांसक्रिप्शन खाली आया — पुनः रिकॉर्ड करें।",
  errorTranscribeFailed: "ट्रांसक्रिप्शन विफल रहा। कृपया पुनः प्रयास करें।",

  // --- Photo intake errors ---
  errorImageProcess:
    "यह छवि प्रोसेस नहीं हो सकी — PNG, JPEG, WebP या GIF फ़ाइल आज़माएँ।",
  errorVisionFailed: "छवि पढ़ना विफल रहा। कृपया पुनः प्रयास करें।",

  // --- Patient header ---
  unnamedPatient: "बेनाम रोगी",
  ageYears: (age: number) => `${age} वर्ष`,
  ageSexUnknown: "आयु और लिंग अज्ञात",

  // --- Risk factor panel ---
  riskFactorsTitle: "जोखिम कारक",
  riskFactorCount: (present: number, absent: number) =>
    `${present} मौजूद · ${absent} नहीं मिले`,
  absentFactorTitle: "रोगी की जानकारी में इस कारक का कोई प्रमाण नहीं मिला",
  verbatimEvidence: "रोगी के नोट्स से निकाला गया मूल शब्दों में प्रमाण",

  // --- Risk panel ---
  riskTitle: "जोखिम आकलन",
  assessedAt: (time: string) => `आकलन: ${time}`,
  predictedProbability: "अनुमानित तीव्र मायोकार्डियल इन्फार्क्शन संभावना",
  pointEstimate: (percent: string) => `बिंदु अनुमान ${percent}`,
  ciCaption: (lower: string, upper: string) =>
    `95% विश्वास अंतराल ${lower}–${upper} · बिंदु अनुमान चिह्नित`,
  mockModelBadge: "नकली मॉडल",
  mockModelTitle: "जोखिम अस्थायी नकली स्कोरर से आ रहा है; असली मॉडल बाद में आएगा",
  modelTitle: (model: string) => `मॉडल: ${model}`,
  topDrivers: "प्रमुख योगदानकर्ता",
  unknownValue: "अज्ञात",
  yesValue: "हाँ",
  noValue: "नहीं",
  driversCaption: "चिह्नित लॉग-ऑड्स योगदान · धनात्मक मान जोखिम बढ़ाता है",
  driversCaptionPoints: "प्रतिशत अंकों में चिह्नित योगदान · धनात्मक मान जोखिम बढ़ाता है",
  noIntervalCaption: "यह मॉडल केवल एक बिंदु अनुमान देता है (कोई विश्वास अंतराल नहीं)।",
  baselineFootnote: (hours: string, baseline: number, ours: number) => {
    const gap = Math.round(Math.abs(ours - baseline) * 10) / 10; // under 2 points is within sampling noise
    const verdict =
      gap < 2
        ? "लगभग समान"
        : ours > baseline
          ? `हमारा मॉडल ${gap} अंक अधिक पकड़ता है`
          : `आधार मॉडल ${gap} अंक अधिक पकड़ता है`;
    return `बिना मास्किंग के प्रशिक्षित आधार मॉडल: ${hours} घंटे पर अपने शीर्ष 10% में ${baseline}% हृदयाघात पकड़ता है। एम्बेडिंग मॉडल: ${ours}% (${verdict})।`;
  },
  baselineFootnoteTitle:
    "यह पूरे समूह का आँकड़ा है, इस मरीज़ का नहीं। मास्किंग मॉडल को आंशिक रूप से छिपे रिकॉर्ड पर प्रशिक्षित करती है ताकि परिणाम आने से पहले भी वह काम करे।",
  imputedNote: (count: number) =>
    `${count} अज्ञात ${count === 1 ? "इनपुट" : "इनपुट"} पर आधारित (अंतराल चौड़ा करता है):`,

  // --- Guidance panel (guideline context card) ---
  guidanceTitle: "दिशा-निर्देश संदर्भ",
  guidanceSubtitle:
    "प्राप्त दिशा-निर्देश अंश दर्ज कारकों के बारे में क्या कहते हैं — यह जोखिम अनुमान नहीं है",
  guidanceLoading: "दिशा-निर्देश संदर्भ प्राप्त किया जा रहा है…",
  guidanceError: "दिशा-निर्देश संदर्भ इस समय उपलब्ध नहीं है।",
  guidanceEmpty: "दर्ज कारकों से मेल खाता कोई दिशा-निर्देश अंश नहीं मिला।",
  guidanceCitations: "सहायक दिशा-निर्देश अंश",
  guidanceCitationNote: "दिशा-निर्देश कोष से मूल शब्दों में · मशीन-सत्यापित",
  guidanceModelTitle: (model: string) => `संदर्भ मॉडल: ${model}`,

  // --- Timeline ---
  timelineTitle: "समयरेखा",
  timelineSubtitle: "सबसे पुरानी पहले — नई जानकारी आने पर प्रोफ़ाइल बढ़ती है",
  entryLanguage: (name: string) => `नोट की भाषा: ${name}`,

  // --- Time scrubber (patient as of a moment after presentation) ---
  scrubTitle: (hour: string) => `घंटा ${hour} पर रोगी`,
  scrubSubtitle: "केवल वही जो इस क्षण तक ज्ञात था — परिणाम उपलब्ध होने पर ही दिखता है",
  scrubComplaint: "प्रस्तुत शिकायत",
  scrubReasons: "भर्ती का कारण",
  scrubComorbidities: "सहरुग्णताएँ",
  scrubVitals: "जीवन-संकेत",
  scrubLabs: "प्रयोगशाला परिणाम",
  scrubEcg: "ईसीजी",
  scrubImaging: "इमेजिंग आदेश",
  scrubNone: "अभी तक कुछ दर्ज नहीं",
  scrubNoneOnRecord: "रिकॉर्ड में कोई नहीं",
  scrubPending: "परिणाम प्रतीक्षित",
  scrubPredictions: "इस क्षण पर मॉडल के पूर्वानुमान",
  scrubModelFull: "सभी साक्ष्य",
  scrubModelNarrow: "ईसीजी और ट्रोपोनिन के बिना",
  scrubBaseline: (value: string) => `साक्ष्य-रहित आधार रेखा ${value}`,
  scrubTrend: "पहले 6 घंटों में अनुमानित संभावना",
  scrubLegendEcg: "ईसीजी",
  scrubLegendTroponin: "ट्रोपोनिन परिणाम",
  scrubSliderLabel: "प्रस्तुति के बाद का समय",
  scrubHour: (hour: string) => `घंटा ${hour}`,
  scrubPlay: "चलाएँ",
  scrubPause: "रोकें",
  scrubNow: "नवीनतम",
  scrubError: "इस क्षण का रोगी डेटा लोड नहीं हो सका।",
  scrubLoading: "लोड हो रहा है…",
  scrubRiskNote: (hour: string) => `घंटा ${hour} पर मॉडल का पूर्वानुमान`,
};
