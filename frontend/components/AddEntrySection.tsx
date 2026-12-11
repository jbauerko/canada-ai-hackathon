"use client";

/**
 * "Add information" form: appends a new entry (visit / lab / diagnostic) to the
 * case. The whole profile refreshes after the backend re-extracts factors and
 * re-assesses risk. A dictation block records or uploads audio and transcribes
 * it into the content field — the clinician reviews and edits before the entry
 * is committed (human-in-the-loop, never auto-submitted). Audio is uploaded
 * in a Cohere-supported container: ogg/opus when the browser can record it,
 * otherwise converted in-browser to 16 kHz mono WAV.
 */

import { useCallback, useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import { ensureSupportedAudio, pickRecorderMimeType } from "@/lib/audio";
import { transcribeAudio } from "@/lib/api";
import type { AddEntryRequest, AddEntryType } from "@/lib/types";
import { entryTypeTerms, languageNames, LOCALES } from "@/lib/i18n/terms";
import { useI18n } from "@/lib/i18n";

const TYPE_OPTIONS: AddEntryType[] = ["visit", "lab", "diagnostic"];

function formatElapsed(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

export function AddEntrySection({
  onAdd,
  busy,
}: {
  /** Resolves true when the entry was added; false (or a throw) keeps the form open. */
  onAdd: (request: AddEntryRequest) => Promise<boolean>;
  busy: boolean;
}) {
  const { locale, t } = useI18n();
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<AddEntryType>("visit");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [submitting, setSubmitting] = useState(false);

  // --- Dictation state -------------------------------------------------------

  const [language, setLanguage] = useState<string>("en");
  const [recording, setRecording] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [audio, setAudio] = useState<{ blob: Blob; name: string } | null>(null);
  const [transcribing, setTranscribing] = useState(false);
  const [dictationError, setDictationError] = useState<string | null>(null);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const audioUrlRef = useRef<string | null>(null);

  /** Stop any live recording and release the mic. Safe to call repeatedly. */
  const stopRecording = useCallback(() => {
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    const recorder = recorderRef.current;
    if (recorder && recorder.state === "recording") recorder.stop();
    recorderRef.current = null;
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
    setRecording(false);
  }, []);

  /** Revoke the current object URL (if any) and drop the preview state. */
  const clearAudio = useCallback(() => {
    if (audioUrlRef.current !== null) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setAudioUrl(null);
    setAudio(null);
  }, []);

  /** Prepare captured audio for upload (convert to WAV when needed), then show it. */
  const attachAudio = useCallback(
    async (blob: Blob, name: string) => {
      let prepared: { blob: Blob; name: string };
      try {
        prepared = await ensureSupportedAudio(blob, name);
      } catch {
        setDictationError(t("errorAudioProcess"));
        return;
      }
      clearAudio();
      const url = URL.createObjectURL(prepared.blob);
      audioUrlRef.current = url;
      setAudioUrl(url);
      setAudio({ blob: prepared.blob, name: prepared.name });
    },
    [clearAudio, t],
  );

  // Release everything on unmount: mic stream, timer, object URL.
  useEffect(() => {
    return () => {
      stopRecording();
      clearAudio();
    };
  }, [stopRecording, clearAudio]);

  const startRecording = useCallback(async () => {
    setDictationError(null);
    if (typeof MediaRecorder === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setDictationError(t("errorRecordingUnsupported"));
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      // Prefer a container Cohere accepts (ogg/opus); webm/mp4 get converted
      // to WAV in attachAudio before upload.
      const mimeType = pickRecorderMimeType();
      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      chunksRef.current = [];
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) chunksRef.current.push(event.data);
      };
      recorder.onstop = () => {
        const type = recorder.mimeType || "audio/webm";
        const blob = new Blob(chunksRef.current, { type });
        if (blob.size === 0) {
          setDictationError(t("errorNoAudioCaptured"));
          return;
        }
        const ext = type.split("/")[1]?.split(";")[0] ?? "webm";
        void attachAudio(blob, `dictation.${ext}`);
      };
      recorderRef.current = recorder;
      clearAudio(); // drop the previous take's preview while re-recording
      recorder.start();
      setRecording(true);
      setElapsedSeconds(0);
      timerRef.current = setInterval(() => setElapsedSeconds((seconds) => seconds + 1), 1000);
    } catch (err) {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
      if (err instanceof DOMException && (err.name === "NotAllowedError" || err.name === "SecurityError")) {
        setDictationError(t("errorMicDenied"));
      } else {
        setDictationError(t("errorMicUnavailable"));
      }
    }
  }, [attachAudio, clearAudio, t]);

  const handleUpload = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      setDictationError(null);
      if (recording) return;
      const file = event.target.files?.[0];
      if (!file) return;
      void attachAudio(file, file.name);
      event.target.value = ""; // allow re-selecting the same file later
    },
    [recording, attachAudio],
  );

  const handleTranscribe = useCallback(async () => {
    const captured = audio;
    if (!captured || transcribing || recording) return;
    setTranscribing(true);
    setDictationError(null);
    try {
      const result = await transcribeAudio(captured.blob, language, captured.name);
      const text = result.text.trim();
      if (!text) {
        setDictationError(t("errorEmptyTranscript"));
        return;
      }
      // The transcript lands in the content field for review: replace when
      // empty, otherwise append after a blank line. No auto-submit.
      setContent((prev) => (prev.trim() ? `${prev}\n\n${text}` : text));
    } catch (err) {
      setDictationError(err instanceof Error ? err.message : t("errorTranscribeFailed"));
    } finally {
      setTranscribing(false);
    }
  }, [audio, language, recording, transcribing, t]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedContent = content.trim();
    if (!trimmedTitle || !trimmedContent || busy || submitting) return;
    setSubmitting(true);
    let added = false;
    try {
      added = await onAdd({ type, title: trimmedTitle, content: trimmedContent });
    } finally {
      setSubmitting(false);
    }
    if (!added) return; // error shown by the page; keep the form as-is for a retry
    // Success: reset every field, drop any dictation take, and collapse the
    // form back to the "+ Add information" button.
    stopRecording();
    clearAudio();
    setDictationError(null);
    setElapsedSeconds(0);
    setLanguage("en");
    setType("visit");
    setTitle("");
    setContent("");
    setOpen(false);
  }

  function handleCancel() {
    stopRecording();
    setOpen(false);
  }

  const inputClass =
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20";

  if (!open) {
    return (
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-slate-900">{t("addInfoTitle")}</h2>
            <p className="mt-0.5 text-sm text-slate-500">{t("addInfoIntro")}</p>
          </div>
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="rounded-lg border border-teal-600 px-4 py-2 text-sm font-semibold text-teal-700 transition hover:bg-teal-50"
          >
            {t("addInfoButton")}
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-base font-semibold text-slate-900">{t("addInfoTitle")}</h2>
      <form onSubmit={handleSubmit} className="mt-4 space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">{t("typeLabel")}</span>
            <select
              value={type}
              onChange={(e) => setType(e.target.value as AddEntryType)}
              className={inputClass}
            >
              {TYPE_OPTIONS.map((option) => (
                <option key={option} value={option}>
                  {entryTypeTerms[locale][option] ?? option}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">
              {t("titleLabel")} <span className="text-red-600">*</span>
            </span>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={t("titlePlaceholder")}
              className={inputClass}
              required
            />
          </label>
        </div>

        {/* --- Dictation block: record or upload audio → transcript --- */}
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium text-slate-700">{t("dictateLabel")}</span>
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20"
              title={t("dictationLanguageTitle")}
            >
              {LOCALES.map((option) => (
                <option key={option} value={option}>
                  {languageNames[option]}
                </option>
              ))}
            </select>
            {recording ? (
              <>
                <span className="flex items-center gap-2 text-sm font-medium text-slate-700">
                  <span className="relative flex h-3 w-3">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-red-400 opacity-75" />
                    <span className="relative inline-flex h-3 w-3 rounded-full bg-red-500" />
                  </span>
                  {t("recordingLabel")(formatElapsed(elapsedSeconds))}
                </span>
                <button
                  type="button"
                  onClick={stopRecording}
                  className="rounded-lg bg-red-600 px-3 py-1.5 text-sm font-semibold text-white transition hover:bg-red-700"
                >
                  {t("stop")}
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => void startRecording()}
                disabled={busy}
                className="rounded-lg border border-teal-600 px-3 py-1.5 text-sm font-semibold text-teal-700 transition hover:bg-teal-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span className="text-red-600">●</span> {t("record")}
              </button>
            )}
            <label
              className={`cursor-pointer rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-600 transition hover:bg-slate-100 ${
                recording || busy ? "pointer-events-none opacity-50" : ""
              }`}
            >
              {t("uploadAudio")}
              <input type="file" accept="audio/*" className="sr-only" onChange={handleUpload} />
            </label>
          </div>
          <p className="mt-2 text-sm text-slate-500">{t("dictationHint")}</p>
          {dictationError && <p className="mt-2 text-sm text-red-600">{dictationError}</p>}
          {audioUrl && (
            <div className="mt-3 space-y-3">
              <audio controls src={audioUrl} className="w-full" />
              <button
                type="button"
                onClick={() => void handleTranscribe()}
                disabled={transcribing || recording || busy}
                className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                {transcribing ? t("transcribing") : t("transcribe")}
              </button>
            </div>
          )}
        </div>

        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">
            {t("contentLabel")} <span className="text-red-600">*</span>
          </span>
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={4}
            placeholder={t("contentPlaceholder")}
            className={inputClass}
            required
          />
        </label>
        <div className="flex gap-3">
          <button
            type="submit"
            disabled={busy || submitting}
            className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {busy || submitting ? t("adding") : t("addToProfile")}
          </button>
          <button
            type="button"
            onClick={handleCancel}
            disabled={busy || submitting}
            className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {t("cancel")}
          </button>
        </div>
      </form>
    </section>
  );
}
