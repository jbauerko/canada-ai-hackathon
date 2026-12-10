"use client";

/**
 * Patient profile header: identity fields plus the case id badge.
 */

import type { PatientProfile } from "@/lib/types";
import { useI18n } from "@/lib/i18n";

export function PatientHeader({ profile, caseId }: { profile: PatientProfile; caseId: string }) {
  const { t } = useI18n();
  return (
    <header className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-teal-100 text-lg font-semibold text-teal-700">
        {profile.name ? profile.name.charAt(0).toUpperCase() : "?"}
      </div>
      <div className="min-w-0">
        <h1 className="truncate text-lg font-semibold text-slate-900">
          {profile.name ?? t("unnamedPatient")}
        </h1>
        <p className="text-sm text-slate-500">
          {[
            profile.age !== null ? t("ageYears")(profile.age) : null,
            profile.sex === "male" ? t("male") : profile.sex === "female" ? t("female") : profile.sex,
          ]
            .filter(Boolean)
            .join(" · ") || t("ageSexUnknown")}
        </p>
      </div>
      <span className="ml-auto rounded-full bg-slate-100 px-3 py-1 font-mono text-xs text-slate-600">
        {caseId}
      </span>
    </header>
  );
}
