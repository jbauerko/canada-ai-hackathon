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

const TYPE_OPTIONS: { value: AddEntryType; label: string }[] = [
  { value: "visit", label: "Visit" },
  { value: "lab", label: "Lab test" },
  { value: "diagnostic", label: "Diagnostic" },
];

const LANGUAGE_OPTIONS: { value: string; label: string }[] = [
  { value: "en", label: "English" },
  { value: "hi", label: "Hindi" },
  { value: "fr", label: "French" },
];

function formatElapsed(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

export function AddEntrySection({
  onAdd,
  busy,
}: {
  onAdd: (request: AddEntryRequest) => void;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [type, setType] = useState<AddEntryType>("visit");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");

  // --- Dictation state -------------------------------------------------------

  const [language, setLanguage] = useState("en");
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
        setDictationError("Couldn't process this audio — try a WAV, MP3, OGG or FLAC file.");
        return;
      }
      clearAudio();
      const url = URL.createObjectURL(prepared.blob);
      audioUrlRef.current = url;
      setAudioUrl(url);
      setAudio({ blob: prepared.blob, name: prepared.name });
    },
    [clearAudio],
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
      setDictationError("Audio recording isn't supported in this browser — upload a file instead.");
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
          setDictationError("No audio was captured — try again.");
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
        setDictationError("Microphone access was denied — allow the mic or upload a file instead.");
      } else {
        setDictationError("Couldn't access the microphone — upload a file instead.");
      }
    }
  }, [attachAudio, clearAudio]);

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
        setDictationError("The transcription came back empty — try re-recording.");
        return;
      }
      // The transcript lands in the content field for review: replace when
      // empty, otherwise append after a blank line. No auto-submit.
      setContent((prev) => (prev.trim() ? `${prev}\n\n${text}` : text));
    } catch (err) {
      setDictationError(err instanceof Error ? err.message : "Transcription failed. Please try again.");
    } finally {
      setTranscribing(false);
    }
  }, [audio, language, recording, transcribing]);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const trimmedTitle = title.trim();
    const trimmedContent = content.trim();
    if (!trimmedTitle || !trimmedContent || busy) return;
    onAdd({ type, title: trimmedTitle, content: trimmedContent });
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
            <h2 className="text-base font-semibold text-slate-900">Add information</h2>
            <p className="mt-0.5 text-sm text-slate-500">
              A new visit, lab test, or diagnostic grows the timeline and refreshes the risk
              assessment.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="rounded-lg border border-teal-600 px-4 py-2 text-sm font-semibold text-teal-700 transition hover:bg-teal-50"
          >
            + Add information
          </button>
        </div>
      </section>
    );
  }

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-base font-semibold text-slate-900">Add information</h2>
      <form onSubmit={handleSubmit} className="mt-4 space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">Type</span>
            <select
              value={type}
              onChange={(e) => setType(e.target.value as AddEntryType)}
              className={inputClass}
            >
              {TYPE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block">
            <span className="mb-1 block text-sm font-medium text-slate-700">
              Title <span className="text-red-600">*</span>
            </span>
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Cardiology follow-up"
              className={inputClass}
              required
            />
          </label>
        </div>

        {/* --- Dictation block: record or upload audio → transcript --- */}
        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium text-slate-700">Dictate note</span>
            <select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm text-slate-900 focus:border-teal-600 focus:outline-none focus:ring-2 focus:ring-teal-600/20"
              title="Dictation language"
            >
              {LANGUAGE_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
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
                  Recording · {formatElapsed(elapsedSeconds)}
                </span>
                <button
                  type="button"
                  onClick={stopRecording}
                  className="rounded-lg bg-red-600 px-3 py-1.5 text-sm font-semibold text-white transition hover:bg-red-700"
                >
                  ■ Stop
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={startRecording}
                disabled={busy}
                className="rounded-lg border border-teal-600 px-3 py-1.5 text-sm font-semibold text-teal-700 transition hover:bg-teal-50 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span className="text-red-600">●</span> Record
              </button>
            )}
            <label
              className={`cursor-pointer rounded-lg border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-600 transition hover:bg-slate-100 ${
                recording || busy ? "pointer-events-none opacity-50" : ""
              }`}
            >
              or upload audio
              <input type="file" accept="audio/*" className="sr-only" onChange={handleUpload} />
            </label>
          </div>
          <p className="mt-2 text-sm text-slate-500">
            Record or upload a note — the transcript fills the content field below for review.
          </p>
          {dictationError && <p className="mt-2 text-sm text-red-600">{dictationError}</p>}
          {audioUrl && (
            <div className="mt-3 space-y-3">
              <audio controls src={audioUrl} className="w-full" />
              <button
                type="button"
                onClick={handleTranscribe}
                disabled={transcribing || recording || busy}
                className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
              >
                {transcribing ? "Transcribing…" : "Transcribe"}
              </button>
            </div>
          )}
        </div>

        <label className="block">
          <span className="mb-1 block text-sm font-medium text-slate-700">
            Content <span className="text-red-600">*</span>
          </span>
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            rows={4}
            placeholder="The note text — findings, results, observations…"
            className={inputClass}
            required
          />
        </label>
        <div className="flex gap-3">
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-teal-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-teal-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {busy ? "Adding…" : "Add to profile"}
          </button>
          <button
            type="button"
            onClick={handleCancel}
            disabled={busy}
            className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 transition hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}
