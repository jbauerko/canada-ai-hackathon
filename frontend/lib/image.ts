/**
 * Image-format helpers for photo intake (see docs/api-contract.md).
 *
 * The vision endpoint accepts png, jpeg, webp and non-animated gif, and
 * caps uploads at 10 MB. Phone cameras shoot far larger files, so photos
 * are prepared in-browser before upload: decoded via createImageBitmap,
 * drawn to a canvas downscaled so the longest side is at most 2048 px,
 * and re-encoded as JPEG — small, sharp enough for print, and always in
 * a supported format. Mirrors lib/audio.ts's role for dictation.
 */

/** MIME types the vision endpoint accepts (jpg is accepted as a jpeg alias). */
const SUPPORTED_TYPES = ["image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"] as const;

/** Downscale target: the longest canvas side never exceeds this many pixels. */
const MAX_EDGE = 2048;

/** JPEG re-encode quality — high enough that small print stays legible. */
const JPEG_QUALITY = 0.85;

/** True when the blob's MIME type is one the vision endpoint accepts. */
export function isSupportedImageType(type: string): boolean {
  return (SUPPORTED_TYPES as readonly string[]).includes(type.toLowerCase().split(";")[0]);
}

/**
 * Make a captured photo uploadable: decode it, downscale so the longest
 * side is <= 2048 px, and re-encode as JPEG. Returns the prepared blob
 * plus the upload filename ("photo.jpg" — the extension tells the
 * server's magic-byte sniffer what container to expect). Throws when the
 * type is unsupported or the pixels cannot be decoded.
 */
export async function prepareImage(file: Blob, name: string): Promise<{ blob: Blob; name: string }> {
  if (!isSupportedImageType(file.type)) {
    throw new Error(`Unsupported image type for ${name}: ${file.type || "unknown"}`);
  }
  if (typeof createImageBitmap === "undefined") {
    throw new Error("createImageBitmap is not supported in this browser");
  }

  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file);
  } catch {
    throw new Error(`Image ${name} could not be decoded`);
  }

  // Downscale with the aspect ratio preserved; never upscale a small image.
  const scale = Math.min(1, MAX_EDGE / Math.max(bitmap.width, bitmap.height));
  const width = Math.max(1, Math.round(bitmap.width * scale));
  const height = Math.max(1, Math.round(bitmap.height * scale));

  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (!context) {
    bitmap.close();
    throw new Error("Canvas 2D context is unavailable");
  }
  context.drawImage(bitmap, 0, 0, width, height);
  bitmap.close(); // release the decoded pixels; the canvas holds the data now

  const encoded = await new Promise<Blob | null>((resolve) =>
    canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY),
  );
  if (!encoded || encoded.size === 0) {
    throw new Error("Image could not be re-encoded");
  }
  return { blob: encoded, name: "photo.jpg" };
}
