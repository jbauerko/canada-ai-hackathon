"use client";

/**
 * Patient summary strip: the name and one Cohere-written description sentence — age, sex, admission
 * reasons and the presenting complaint as natural prose, generated server-side and cached per its
 * inputs. Until the sentence lands (or when its call fails) the bar keeps the deterministic
 * demographics line. Everything it used to repeat — confidence, driver findings, documented
 * factors — lives on the risk card below. The add-info and export actions ride on the right.
 */

import type { ReactNode } from "react";
import type { PatientProfile } from "@/lib/types";
import { useI18n } from "@/lib/i18n";

export function PatientSummaryBar({
  profile,
  description,
  action,
}: {
  profile: PatientProfile;
  /** The generated one-sentence description; null while it loads or when its call failed. */
  description?: string | null;
  /** Compact action on the right (the add-information button). */
  action?: ReactNode;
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
          {action}
        </div>
      </div>
    </section>
  );
}
