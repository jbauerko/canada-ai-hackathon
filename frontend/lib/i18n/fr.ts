/**
 * French (Canadian clinical terminology) UI dictionary.
 * Must match the English dictionary's shape (Dictionary = typeof en).
 */

import type { Dictionary } from "./en";

export const fr: Dictionary = {
  // --- App chrome (page header, error banner, mock badge) ---
  eyebrow: "Risque cardiovasculaire",
  appTitle: "Profil du patient et explorateur de risque",
  languageLabel: "Langue",
  mockBadge: "Serveur injoignable — données simulées affichées",
  mockBadgeTitle:
    "Le serveur configuré comme base d'API est injoignable; des données simulées intégrées sont donc utilisées",
  dismiss: "Fermer",
  resetForm: "Réinitialiser",
  noRiskYet: "Aucune évaluation du risque pour le moment.",
  newPatient: "Nouveau patient",
  newPatientConfirm: "Commencer un nouveau patient ? Le profil actuel sera effacé.",
  loadingProfile: "Chargement…",

  // --- Error messages ---
  errorGeneric: "Une erreur s'est produite. Veuillez réessayer.",
  error404: "Dossier inconnu.",
  error422: "Les informations soumises sont invalides.",
  error413: "Le fichier audio est trop volumineux (limite de 25 Mo).",
  error502: "Le service amont a échoué. Veuillez réessayer.",
  error503: "Le service est limité en débit. Veuillez réessayer dans un instant.",
  errorUnreachable: "Impossible de joindre le serveur.",

  // --- Intake form ---
  intakeHeading: "Nouveau patient",
  intakeIntro:
    "Remplissez les détails du patient, ou collez la note d'admission — les champs correspondants se remplissent automatiquement.",
  nameLabel: "Nom",
  ageLabel: "Âge",
  sexLabel: "Sexe",
  optional: "Facultatif",
  male: "Homme",
  female: "Femme",
  reasonLabel: "Motif d'admission",
  hpiLabel: "Histoire de la maladie actuelle",
  pmhLabel: "Antécédents médicaux (un par ligne)",
  medsLabel: "Médicaments à domicile (un par ligne)",
  allergiesLabel: "Allergies",
  socialLabel: "Antécédents sociaux",
  familyLabel: "Antécédents familiaux",
  intakeNoteLabel: "Autres détails (signes vitaux, analyses, ECG…)",
  intakeNotePlaceholder:
    "Collez ici la note d'admission complète — les champs se remplissent automatiquement; signes vitaux, analyses et ECG restent dans cette zone.",
  extractBusy: "Extraction des détails…",
  extractFailed: "Impossible de remplir automatiquement — saisissez les champs manuellement.",
  createProfile: "Créer le profil du patient",
  creatingProfile: "Création du profil…",

  // --- Add-entry section ---
  addInfoTitle: "Ajouter de l'information",
  addInfoIntro:
    "Une nouvelle visite, un nouveau test de laboratoire ou un examen diagnostique enrichit la chronologie et actualise l'évaluation du risque.",
  addInfoButton: "+ Ajouter de l'information",
  typeLabel: "Type",
  titleLabel: "Titre",
  titlePlaceholder: "p. ex. Suivi en cardiologie",
  dictateLabel: "Dicter une note",
  dictationLanguageTitle: "Langue de la dictée",
  recordingLabel: (time: string) => `Enregistrement · ${time}`,
  stop: "■ Arrêter",
  record: "Enregistrer",
  uploadAudio: "ou téléverser un fichier audio",
  dictationHint:
    "Enregistrez ou téléversez une note — la transcription remplit le champ ci-dessous pour révision.",
  transcribe: "Transcrire",
  transcribing: "Transcription…",
  dictationReset: "Réinitialiser",
  vitalsLabel: "Signes vitaux",
  bpLabel: "Tension artérielle",
  hrLabel: "Fréquence cardiaque",
  rrLabel: "Fréquence respiratoire",
  tempLabel: "Température",
  spo2Label: "SpO₂",
  labsLabel: "Résultats de laboratoire (un par ligne)",
  ecgLabel: "Résultats de l'ECG",
  contentLabel: "Contenu",
  contentPlaceholder: "Le texte de la note — constatations, résultats, observations…",
  addToProfile: "Ajouter au profil",
  adding: "Ajout…",
  cancel: "Annuler",

  // --- Dictation errors ---
  errorAudioProcess:
    "Impossible de traiter ce fichier audio — essayez un fichier WAV, MP3, OGG ou FLAC.",
  errorRecordingUnsupported:
    "L'enregistrement audio n'est pas pris en charge par ce navigateur — téléversez plutôt un fichier.",
  errorNoAudioCaptured: "Aucun son n'a été capté — réessayez.",
  errorMicDenied:
    "L'accès au microphone a été refusé — autorisez le micro ou téléversez plutôt un fichier.",
  errorMicUnavailable: "Impossible d'accéder au microphone — téléversez plutôt un fichier.",
  errorEmptyTranscript: "La transcription est revenue vide — réessayez l'enregistrement.",
  errorTranscribeFailed: "La transcription a échoué. Veuillez réessayer.",

  // --- Patient header ---
  unnamedPatient: "Patient sans nom",
  ageYears: (age: number) => `${age} ans`,
  ageSexUnknown: "Âge et sexe inconnus",

  // --- Risk factor panel ---
  riskFactorsTitle: "Facteurs de risque",
  riskFactorCount: (present: number, absent: number) =>
    `${present} présents · ${absent} non trouvés`,
  absentFactorTitle:
    "Aucun indice de ce facteur n'a été trouvé dans les informations du patient",
  verbatimEvidence: "Preuve textuelle exacte extraite des notes du patient",

  // --- Risk panel ---
  riskTitle: "Évaluation du risque",
  assessedAt: (time: string) => `Évalué le ${time}`,
  predictedProbability: "probabilité prédite d'infarctus du myocarde aigu",
  pointEstimate: (percent: string) => `Estimation ponctuelle ${percent}`,
  ciCaption: (lower: string, upper: string) =>
    `Intervalle de confiance à 95 % ${lower}–${upper} · estimation ponctuelle marquée`,
  mockModelBadge: "MODÈLE SIMULÉ",
  mockModelTitle:
    "Le risque provient du simulateur provisoire; le vrai modèle arrivera plus tard",
  modelTitle: (model: string) => `Modèle : ${model}`,
  topDrivers: "Principaux facteurs contributifs",
  unknownValue: "inconnu",
  yesValue: "oui",
  noValue: "non",
  driversCaption: "Contributions log-odds signées · une valeur positive augmente le risque",
  imputedNote: (count: number) =>
    `Basé sur ${count} ${
      count === 1 ? "entrée inconnue" : "entrées inconnues"
    } (élargit l'intervalle) :`,

  // --- Timeline ---
  timelineTitle: "Chronologie",
  timelineSubtitle: "De la plus ancienne à la plus récente — le profil évolue à mesure que de nouvelles informations arrivent",
  entryLanguage: (name: string) => `Langue de la note : ${name}`,
};
