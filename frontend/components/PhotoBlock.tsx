"use client";

/**
 * Shared photo block: attach or capture a photo (ECG printout, lab report)
 * → POST /vision → hand the transcription to the parent for review
 * (human-in-the-loop, never auto-submitted). Used by the add-information
 * form; reusable from the intake form like DictationBlock. Photos are
 * downscaled in-browser to JPEG (longest side <= 2048 px) before upload.
 */

import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { prepareImage } from "@/lib/image";
import { readImage } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export function PhotoBlock({
  onTranscribed,
  onProcessingChange,
  disabled = false,
}: {
  /** Receives the transcription to merge into the parent's target field. */
  onTranscribed: (text: string) => void;
  /** Told when the photo is being read, so the parent can show the boxes it will fill as loading. */
  onProcessingChange?: (processing: boolean) => void;
  /** Disable every control while the parent is busy. */
  disabled?: boolean;
}) {
  const { t } = useI18n();
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [photo, setPhoto] = useState<{ blob: Blob; name: string } | null>(null);
  const [readingImage, setReadingImage] = useState(false);
  const [photoError, setPhotoError] = useState<string | null>(null);

  const photoUrlRef = useRef<string | null>(null);

  /** Revoke the current photo object URL (if any) and drop the preview. */
  const clearPhoto = useCallback(() => {
    if (photoUrlRef.current !== null) {
      URL.revokeObjectURL(photoUrlRef.current);
      photoUrlRef.current = null;
    }
    setPhotoUrl(null);
    setPhoto(null);
  }, []);

  /** Prepare a captured photo for upload (downscale + re-encode to JPEG),
   *  then show its preview. */
  const attachPhoto = useCallback(
    async (file: File) => {
      let prepared: { blob: Blob; name: string };
      try {
        prepared = await prepareImage(file, file.name);
      } catch {
        setPhotoError(t("errorImageProcess"));
        return;
      }
      clearPhoto(); // drop the previous photo's preview
      const url = URL.createObjectURL(prepared.blob);
      photoUrlRef.current = url;
      setPhotoUrl(url);
      setPhoto({ blob: prepared.blob, name: prepared.name });
    },
    [clearPhoto, t],
  );

  // Release the object URL on unmount (the modal unmounts this block when
  // the dialog closes, which drops the photo).
  useEffect(() => clearPhoto, [clearPhoto]);

  const handleUpload = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => {
      setPhotoError(null);
      const file = event.target.files?.[0];
      if (!file) return;
      void attachPhoto(file);
      event.target.value = ""; // allow re-selecting the same file later
    },
    [attachPhoto],
  );

  /** Restore the block's original state: drop the photo and its preview and
   * clear errors. Text already transcribed into the parent field is untouched. */
  const handleReset = useCallback(() => {
    clearPhoto();
    setPhotoError(null);
  }, [clearPhoto]);

  const handleReadImage = useCallback(async () => {
    const captured = photo;
    if (!captured || readingImage) return;
    setReadingImage(true);
    onProcessingChange?.(true);
    setPhotoError(null);
    try {
      const result = await readImage(captured.blob, captured.name);
      const text = result.text.trim();
      if (!text) {
        setPhotoError(t("errorVisionFailed"));
        return;
      }
      // The transcription goes to the parent's target field for review. No auto-submit.
      onTranscribed(text);
    } catch (err) {
      setPhotoError(err instanceof Error ? err.message : t("errorVisionFailed"));
    } finally {
      setReadingImage(false);
      onProcessingChange?.(false);
    }
  }, [photo, readingImage, onTranscribed, onProcessingChange, t]);

  return (
    <div className="rounded-md border border-stone-200 bg-stone-50 p-4">
      <div className="flex flex-wrap items-center gap-3">
        <label
          className={`cursor-pointer rounded-[4px] border border-stone-300 px-3 py-1.5 text-sm font-medium text-stone-600 transition hover:bg-stone-100 ${
            readingImage || disabled ? "pointer-events-none opacity-50" : ""
          }`}
        >
          {t("attachPhoto")}
          {/* capture="environment" opens the rear camera on mobile;
              desktops fall back to the file picker */}
          <input
            type="file"
            accept="image/*"
            capture="environment"
            className="sr-only"
            onChange={handleUpload}
          />
        </label>
      </div>
      <p className="mt-2 text-sm text-stone-500">{t("photoHint")}</p>
      {photoError && <p className="mt-2 text-sm text-red-600">{photoError}</p>}
      {photoUrl && (
        <div className="mt-3 space-y-3">
          {/* Object URL of the prepared photo; revoked in clearPhoto */}
          {/* eslint-disable-next-line @next/next/no-img-element -- a preview of a just-attached blob, not an optimized asset */}
          <img
            src={photoUrl}
            alt={t("photoAlt")}
            className="max-h-64 w-auto rounded-[4px] border border-stone-200 bg-white object-contain"
          />
          <div className="flex gap-3">
            <button
              type="button"
              onClick={() => void handleReadImage()}
              disabled={readingImage || disabled}
              className="rounded-[4px] bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-700 disabled:cursor-not-allowed disabled:bg-stone-300"
            >
              {readingImage ? t("readingImage") : t("readImage")}
            </button>
            <button
              type="button"
              onClick={handleReset}
              disabled={readingImage || disabled}
              className="rounded-[4px] px-4 py-2 text-sm font-medium text-stone-600 transition hover:bg-stone-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {t("photoReset")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
