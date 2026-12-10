/**
 * Audio-format helpers for dictation (see docs/api-contract.md).
 *
 * Cohere's transcribe API accepts only flac, mp3, mpeg, mpga, ogg and wav.
 * Browsers record webm (Chrome/Firefox) or mp4 (Safari), so recordings and
 * unsupported uploads are converted in-browser to 16 kHz mono WAV — small,
 * universally accepted, and plenty for speech.
 */

/** File extensions Cohere's transcribe API accepts. */
const SUPPORTED_EXTENSIONS = ["flac", "mp3", "mpeg", "mpga", "ogg", "wav"] as const;

/**
 * MediaRecorder MIME candidates, best first: ogg/opus is accepted by Cohere
 * as recorded; webm/mp4 recordings get converted to WAV before upload.
 */
const RECORDER_MIME_CANDIDATES = [
  "audio/ogg;codecs=opus",
  "audio/ogg",
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/mp4",
];

/** The best MediaRecorder mimeType this browser supports, or undefined. */
export function pickRecorderMimeType(): string | undefined {
  if (typeof MediaRecorder === "undefined") return undefined;
  return RECORDER_MIME_CANDIDATES.find((type) => MediaRecorder.isTypeSupported(type));
}

/** True when the filename already carries a Cohere-supported extension. */
export function isSupportedAudioName(name: string): boolean {
  const ext = name.toLowerCase().split(".").pop() ?? "";
  return (SUPPORTED_EXTENSIONS as readonly string[]).includes(ext);
}

/** The parts of AudioBuffer the WAV encoder needs (test-friendly). */
type DecodedAudio = {
  sampleRate: number;
  length: number;
  getChannelData(channel: number): Float32Array;
};

/** Encode mono audio as a 16-bit PCM WAV Blob (RIFF header included). */
export function encodeWav(buffer: DecodedAudio): Blob {
  const samples = buffer.getChannelData(0);
  const dataSize = samples.length * 2; // 16-bit mono
  const view = new DataView(new ArrayBuffer(44 + dataSize));
  const writeString = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i));
  };
  writeString(0, "RIFF");
  view.setUint32(4, 36 + dataSize, true);
  writeString(8, "WAVE");
  writeString(12, "fmt ");
  view.setUint32(16, 16, true); // fmt chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, buffer.sampleRate, true);
  view.setUint32(28, buffer.sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  writeString(36, "data");
  view.setUint32(40, dataSize, true);
  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }
  return new Blob([view.buffer], { type: "audio/wav" });
}

/** Decode any browser-playable Blob and render it as 16 kHz mono WAV. */
export async function toWav16kMono(blob: Blob): Promise<Blob> {
  const decodeCtx = new AudioContext();
  let decoded: AudioBuffer;
  try {
    decoded = await decodeCtx.decodeAudioData(await blob.arrayBuffer());
  } finally {
    void decodeCtx.close();
  }
  const offline = new OfflineAudioContext(
    1,
    Math.max(1, Math.ceil(decoded.duration * 16000)),
    16000,
  );
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start();
  const rendered = await offline.startRendering();
  return encodeWav(rendered);
}

/**
 * Make a captured blob/name uploadable: passthrough when the name already
 * carries a supported extension, conversion to 16 kHz mono WAV otherwise.
 */
export async function ensureSupportedAudio(
  blob: Blob,
  name: string,
): Promise<{ blob: Blob; name: string }> {
  if (isSupportedAudioName(name)) return { blob, name };
  return { blob: await toWav16kMono(blob), name: "dictation.wav" };
}
