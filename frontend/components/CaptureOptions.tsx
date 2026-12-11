"use client";

/**
 * Three ways to bring information in — attach a file, photograph a page, dictate — as side-by-side options. Picking
 * one opens its panel underneath; picking it again closes it. Shared by the new-patient form and the add-information
 * dialog, which supply the panels.
 */

import { useState, type ReactNode } from "react";
import { useI18n } from "@/lib/i18n";

export type CaptureMethod = "attach" | "photo" | "dictate";

const METHODS: ReadonlyArray<{
  id: CaptureMethod;
  label: "captureAttach" | "capturePhoto" | "captureDictate";
  hint: "captureAttachHint" | "capturePhotoHint" | "captureDictateHint";
}> = [
  { id: "attach", label: "captureAttach", hint: "captureAttachHint" },
  { id: "photo", label: "capturePhoto", hint: "capturePhotoHint" },
  { id: "dictate", label: "captureDictate", hint: "captureDictateHint" },
];

export function CaptureOptions({
  panels,
  initial = null,
  disabled = false,
}: {
  panels: Record<CaptureMethod, ReactNode>;
  /** The option open at first, if any. */
  initial?: CaptureMethod | null;
  disabled?: boolean;
}) {
  const { t } = useI18n();
  const [method, setMethod] = useState<CaptureMethod | null>(initial);
  return (
    <div>
      <div role="group" aria-label={t("captureTitle")} className="grid grid-cols-3 gap-2">
        {METHODS.map(({ id, label, hint }) => {
          const active = method === id;
          return (
            <button
              key={id}
              type="button"
              aria-pressed={active}
              disabled={disabled}
              onClick={() => setMethod(active ? null : id)}
              className={`flex flex-col items-start rounded-[4px] border px-3 py-2 text-left transition disabled:cursor-not-allowed disabled:opacity-50 ${
                active ? "border-stone-900 bg-stone-900 text-white" : "border-stone-300 bg-white text-stone-900 hover:bg-stone-100"
              }`}
            >
              <span className="text-sm font-semibold">{t(label)}</span>
              <span className={`mt-0.5 text-xs ${active ? "text-stone-300" : "text-stone-500"}`}>{t(hint)}</span>
            </button>
          );
        })}
      </div>
      {method && <div className="mt-3">{panels[method]}</div>}
    </div>
  );
}
