"use client";

/**
 * Start screen when no patient is open: choose a saved patient or add a new one.
 * Both options stay one click apart; the picker is the default because most
 * visits are to patients who already exist.
 */

import { useState } from "react";
import type { CreateCaseRequest } from "@/lib/types";
import { useI18n } from "@/lib/i18n";
import { IntakeForm } from "./IntakeForm";
import { PatientPicker } from "./PatientPicker";

type Tab = "select" | "new";

export function PatientStart({
  onCreate,
  createBusy,
  onSelect,
  selectBusy,
  onListed,
}: {
  onCreate: (request: CreateCaseRequest) => void;
  createBusy: boolean;
  onSelect: (caseId: string) => void;
  selectBusy: boolean;
  /** Stable callback invoked after each patient list response. */
  onListed?: () => void;
}) {
  const { t } = useI18n();
  const [tab, setTab] = useState<Tab>("select");

  const tabClass = (active: boolean) =>
    `flex-1 rounded-lg px-4 py-2 text-sm font-medium transition ${
      active ? "bg-white text-teal-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
    }`;

  return (
    <div>
      <div
        role="tablist"
        className="mx-auto mb-6 flex w-full max-w-xl gap-1 rounded-xl bg-slate-100 p-1"
      >
        <button
          type="button"
          role="tab"
          aria-selected={tab === "select"}
          onClick={() => setTab("select")}
          className={tabClass(tab === "select")}
        >
          {t("selectTab")}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === "new"}
          onClick={() => setTab("new")}
          className={tabClass(tab === "new")}
        >
          {t("newTab")}
        </button>
      </div>
      {tab === "select" ? (
        <PatientPicker onSelect={onSelect} busy={selectBusy} onListed={onListed} />
      ) : (
        <IntakeForm onSubmit={onCreate} busy={createBusy} />
      )}
    </div>
  );
}
