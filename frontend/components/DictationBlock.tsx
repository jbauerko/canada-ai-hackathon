"use client";

/**
 * Shared dictation block: record (or upload) audio → POST /transcribe →
 * hand the transcript to the parent for review (human-in-the-loop, never
 * auto-submitted). Used by the intake form ("New patient") and the
 * add-information form. Audio is uploaded in a Cohere-supported container:
 * ogg/opus when the browser can record it, otherwise converted in-browser
 * to 16 kHz mono WAV.
 */

import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { ensureSupportedAudio, pickRecorderMimeType } from "@/lib/audio";
import { transcribeAudio } from "@/lib/api";
import { LOCALES, languageNames, useI18n } from "@/lib/i18n";

function formatElapsed(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

export function DictationBlock({
  onTranscribed,
  onProcessingChange,
  disabled = false,
}: {
  /** Receives the transcript to merge into the parent's target field. */
  onTranscribed: (text: string) => Promise<void>;
  onProcessingChange: (processing: boolean) => void;
  /** Disable every control while the parent is busy. */
  disabled?: boolean;
}) {
  const { t } = useI18n();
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
  const requestRef = useRef<AbortController | null>(null);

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

  /** Prepare the preview and automatically send the take for transcription. */
  const attachAudio = useCallback(
    async (blob: Blob, name: string) => {
      if (requestRef.current) return;
      const controller = new AbortController();
      requestRef.current = controller;
      setTranscribing(true);
      setDictationError(null);
      onProcessingChange(true);
      let prepared = false;
      try {
        const take = await ensureSupportedAudio(blob, name);
        if (controller.signal.aborted) return;
        prepared = true;
        clearAudio();
        const url = URL.createObjectURL(take.blob);
        audioUrlRef.current = url;
        setAudioUrl(url);
        setAudio(take);
        const result = await transcribeAudio(take.blob, language, take.name, controller.signal);
        if (controller.signal.aborted) return;
        const text = result.text.trim();
        if (!text) {
          setDictationError(t("errorEmptyTranscript"));
          return;
        }
        await onTranscribed(text);
      } catch (error) {
        if (!controller.signal.aborted) setDictationError(!prepared ? t("errorAudioProcess")
          : error instanceof Error ? error.message : t("errorTranscribeFailed"));
      } finally {
        if (requestRef.current === controller) {
          requestRef.current = null;
          setTranscribing(false);
          onProcessingChange(false);
        }
      }
    },
    [clearAudio, language, onProcessingChange, onTranscribed, t],
  );

  // Release everything on unmount: mic stream, timer, object URL.
  useEffect(() => {
    return () => {
      requestRef.current?.abort();
      requestRef.current = null;
      if (recorderRef.current) recorderRef.current.onstop = null;
      stopRecording();
      clearAudio();
      onProcessingChange(false);
    };
  }, [stopRecording, clearAudio, onProcessingChange]);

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
      if (recording || disabled || requestRef.current) return;
      const file = event.target.files?.[0];
      if (!file) return;
      void attachAudio(file, file.name);
      event.target.value = ""; // allow re-selecting the same file later
    },
    [recording, disabled, attachAudio],
  );

  /** Restore the block's original state: stop any live recording, drop the
   * take and its preview, clear errors and the timer. The chosen dictation
   * language is kept; transcript already in the parent field is untouched. */
  const handleReset = useCallback(() => {
    if (recording) stopRecording();
    clearAudio();
    setDictationError(null);
    setElapsedSeconds(0);
  }, [recording, stopRecording, clearAudio]);

  return (
    <div className="rounded-md border border-stone-200 bg-stone-50 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm font-medium text-stone-700">{t("dictateLabel")}</span>
        <select
          value={language}
          disabled={recording || transcribing || disabled}
          onChange={(e) => setLanguage(e.target.value)}
          className="rounded-[4px] border border-stone-300 bg-white px-2.5 py-1.5 text-sm text-stone-900 focus:border-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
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
            <span className="flex items-center gap-2 text-sm font-medium text-stone-700">
              <span className="relative flex h-3 w-3">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-red-400 opacity-75" />
                <span className="relative inline-flex h-3 w-3 rounded-full bg-red-500" />
              </span>
              {t("recordingLabel")(formatElapsed(elapsedSeconds))}
            </span>
            <button
              type="button"
              onClick={stopRecording}
              className="rounded-[4px] bg-red-600 px-3 py-1.5 text-sm font-semibold text-white transition hover:bg-red-700"
            >
              {t("stop")}
            </button>
          </>
        ) : (
          <button
            type="button"
            onClick={() => void startRecording()}
            disabled={disabled || transcribing}
            className="rounded-[4px] border border-stone-900 px-3 py-1.5 text-sm font-semibold text-stone-900 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <span className="text-red-600">●</span> {t("record")}
          </button>
        )}
        <label
          className={`cursor-pointer rounded-[4px] border border-stone-300 px-3 py-1.5 text-sm font-medium text-stone-600 transition hover:bg-stone-100 ${
            recording || transcribing || disabled ? "pointer-events-none opacity-50" : ""
          }`}
        >
          {t("uploadAudio")}
          <input type="file" accept="audio/*" className="sr-only" onChange={handleUpload} disabled={recording || transcribing || disabled} />
        </label>
      </div>
      <p className="mt-2 text-sm text-stone-500">{t("dictationHint")}</p>
      {transcribing && <p role="status" className="mt-2 text-sm text-stone-700">{t("transcribing")}</p>}
      {dictationError && <p className="mt-2 text-sm text-red-600">{dictationError}</p>}
      {audioUrl && (
        <div className="mt-3 space-y-3">
          <audio controls src={audioUrl} className="w-full" />
          <div className="flex gap-3">
            {dictationError && audio && <button
              type="button"
              onClick={() => void attachAudio(audio.blob, audio.name)}
              disabled={transcribing || recording || disabled}
              className="rounded-[4px] bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-700 disabled:cursor-not-allowed disabled:bg-stone-300"
            >
              {t("transcribe")}
            </button>}
            <button
              type="button"
              onClick={handleReset}
              disabled={transcribing || disabled}
              className="rounded-[4px] px-4 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {t("dictationReset")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
