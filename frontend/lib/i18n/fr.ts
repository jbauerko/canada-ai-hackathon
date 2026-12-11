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

  // --- Patient selection ---
  selectTab: "Choisir un patient existant",
  newTab: "Ajouter un nouveau patient",
  switchPatient: "Changer de patient",
  selectIntro: "Ouvrez un patient enregistré pour consulter son profil et ajouter de nouvelles informations.",
  searchLabel: "Rechercher des patients",
  searchPlaceholder: "Rechercher par nom, identifiant, plainte ou motif…",
  patientCount: (total: number) => `${total} ${total === 1 ? "patient" : "patients"}`,
  patientRange: (from: number, to: number, total: number) => `${from}–${to} sur ${total}`,
  previousPage: "Précédent",
  nextPage: "Suivant",
  noPatientsFound: "Aucun patient ne correspond à votre recherche.",
  noPatientsYet: "Aucun patient enregistré. Ajoutez un nouveau patient pour commencer.",
  loadingPatients: "Chargement des patients…",
  patientListError: "Impossible de charger la liste des patients.",
  openingPatient: "Ouverture…",
  hospitalLabel: (n: number) => `Hôpital ${n}`,
  riskShort: (percent: string) => `Risque ${percent}`,
  syntheticBadge: "Synthétique",

  // --- Intake form ---
  intakeHeading: "Nouveau patient",
  intakeIntro:
    "Commencez par une note d'admission. Le profil mettra en évidence les facteurs de risque et une première évaluation du risque, puis évoluera à mesure que de nouvelles informations arrivent.",
  nameLabel: "Nom",
  ageLabel: "Âge",
  sexLabel: "Sexe",
  optional: "Facultatif",
  male: "Homme",
  female: "Femme",
  intakeNoteLabel: "Note d'admission",
  intakeNotePlaceholder:
    "Note d'admission clinique, p. ex. motif de consultation, antécédents, médicaments, antécédents familiaux…",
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
  photoReset: "Réinitialiser",
  attachPhoto: "Joindre une photo",
  photoHint:
    "Joignez ou prenez en photo un tracé d'ECG ou un rapport de laboratoire — la transcription remplit le champ ci-dessous pour révision.",
  readImage: "Lire l'image",
  readingImage: "Lecture de l'image…",
  photoAlt: "Aperçu de la photo jointe",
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

  // --- Photo intake errors ---
  errorImageProcess:
    "Impossible de traiter cette image — essayez un fichier PNG, JPEG, WebP ou GIF.",
  errorVisionFailed: "La lecture de l'image a échoué. Veuillez réessayer.",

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
  driversCaptionPoints: "Contributions signées en points de pourcentage · une valeur positive augmente le risque",
  noIntervalCaption: "Ce modèle fournit seulement une estimation ponctuelle (pas d'intervalle de confiance).",
  imputedNote: (count: number) =>
    `Basé sur ${count} ${
      count === 1 ? "entrée inconnue" : "entrées inconnues"
    } (élargit l'intervalle) :`,

  // --- Guidance panel (guideline context card) ---
  guidanceTitle: "Contexte des lignes directrices",
  guidanceSubtitle:
    "Ce que les passages récupérés des lignes directrices indiquent au sujet des facteurs documentés — et non une estimation du risque",
  guidanceLoading: "Récupération du contexte des lignes directrices…",
  guidanceError: "Le contexte des lignes directrices est indisponible pour le moment.",
  guidanceEmpty: "Aucun passage des lignes directrices ne correspond aux facteurs documentés.",
  guidanceCitations: "Extraits des lignes directrices à l'appui",
  guidanceCitationNote:
    "Texte exact tiré du corpus de lignes directrices · validation automatisée",
  guidanceModelTitle: (model: string) => `Modèle de contexte : ${model}`,

  // --- Timeline ---
  timelineTitle: "Chronologie",
  timelineSubtitle: "De la plus ancienne à la plus récente — le profil évolue à mesure que de nouvelles informations arrivent",
  entryLanguage: (name: string) => `Langue de la note : ${name}`,

  // --- Time scrubber (patient as of a moment after presentation) ---
  scrubTitle: (hour: string) => `Patient à l'heure ${hour}`,
  scrubSubtitle: "Seulement ce qui était connu à ce moment — un résultat apparaît dès qu'il est disponible",
  scrubComplaint: "Motif de consultation",
  scrubReasons: "Motif d'admission",
  scrubComorbidities: "Comorbidités",
  scrubVitals: "Signes vitaux",
  scrubLabs: "Résultats de laboratoire",
  scrubEcg: "ECG",
  scrubImaging: "Examens d'imagerie demandés",
  scrubNone: "Rien d'enregistré pour le moment",
  scrubNoneOnRecord: "Aucune au dossier",
  scrubPending: "résultat en attente",
  scrubPredictions: "Prédictions des modèles à ce moment",
  scrubModelFull: "Toutes les données",
  scrubModelNarrow: "Sans ECG ni troponine",
  scrubBaseline: (value: string) => `référence sans données ${value}`,
  scrubTrend: "Probabilité prédite pendant les 6 premières heures",
  scrubLegendEcg: "ECG",
  scrubLegendTroponin: "résultat de troponine",
  scrubSliderLabel: "Temps écoulé depuis la présentation",
  scrubHour: (hour: string) => `Heure ${hour}`,
  scrubPlay: "Lecture",
  scrubPause: "Pause",
  scrubNow: "Dernier",
  scrubError: "Impossible de charger le patient à ce moment.",
  scrubLoading: "Chargement…",
  scrubRiskNote: (hour: string) => `Prédiction du modèle à l'heure ${hour}`,
};
