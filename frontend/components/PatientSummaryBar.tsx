"use client";

/**
 * Patient summary strip: the name and one Cohere-written description sentence — age, sex, admission
 * reasons and the presenting complaint as natural prose, generated server-side and cached per its
 * inputs. Until the sentence lands (or when its call fails) the bar keeps the deterministic
 * demographics line. Everything it used to repeat — confidence, driver findings, documented
 * factors — lives on the risk card below. The add-info action rides on the right; the copy button
 * opens the editable handoff.
 */

import type { ReactNode } from "react";
import type { PatientProfile } from "@/lib/types";
import { useI18n } from "@/lib/i18n";

export function PatientSummaryBar({
  profile,
  description,
  action,
  onCopy,
}: {
  profile: PatientProfile;
  /** The generated one-sentence description; null while it loads or when its call failed. */
  description?: string | null;
  /** Compact action on the right (the add-information button). */
  action?: ReactNode;
  /** Opens the editable handoff summary for copying (the export menu's preview). */
  onCopy?: () => void;
}) {
  const { t } = useI18n();

  const name = profile.name ?? t("unnamedPatient");
  const demographics =
    [
      profile.age !== null ? t("ageYears")(profile.age) : null,
      profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : null,
    ]
      .filter(Boolean)
      .join(" · ") || t("ageSexUnknown");

  return (
    <section className="rounded-md border border-stone-200 bg-white px-4 py-3">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2">
        <div className="min-w-0 flex-1 space-y-1 text-sm">
          <p className="font-semibold text-stone-900">{name}</p>
          <p className="text-stone-600">{description?.trim() ? description : demographics}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {onCopy && (
            <button
              type="button"
              onClick={onCopy}
              aria-label={t("copySummary")}
              title={t("copySummary")}
              className="rounded-[4px] border border-stone-300 p-1.5 text-stone-600 transition hover:bg-stone-100 hover:text-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
            >
              <svg xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24" strokeWidth={1.5}
                stroke="currentColor" aria-hidden="true" className="h-4 w-4">
                <rect width="14" height="14" x="8" y="8" rx="2" />
                <path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2" />
              </svg>
            </button>
          )}
          {action}
        </div>
      </div>
    </section>
  );
}
