"use client";

/**
 * App shell: the patient sidebar beside the page content. On lg+ the
 * sidebar is a static column; on small screens it becomes a slide-over
 * drawer opened from a compact top bar (hamburger), the standard clinical
 * chrome compromise — the full patient list stays one tap away.
 *
 * The sidebar content arrives as a render prop receiving the drawer's
 * `close` callback, so navigating (selecting a patient, starting a new
 * one) dismisses the drawer on mobile and is a no-op on desktop.
 *
 * Legacy teal/slate system (see DESIGN.md: the printed-chart tokens belong
 * to /preview only).
 */

import { useEffect, useState, type ReactNode } from "react";
import { useI18n } from "@/lib/i18n";

export function AppShell({
  sidebar,
  children,
}: {
  /** Render prop: receives the callback that closes the mobile drawer. */
  sidebar: (close: () => void) => ReactNode;
  children: ReactNode;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);

  // Escape closes the drawer; matches the Add-entry dialog convention.
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") close();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  return (
    <div className="flex min-h-dvh">
      {/* Backdrop: click to close (mobile drawer only) */}
      {open && (
        <div
          className="fixed inset-0 z-30 bg-stone-900/40 lg:hidden"
          onClick={close}
          aria-hidden="true"
        />
      )}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-72 shrink-0 flex-col border-r border-stone-200 bg-white transition-transform duration-150 lg:sticky lg:top-0 lg:z-auto lg:h-dvh lg:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        {sidebar(close)}
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Compact top bar (mobile only): opens the drawer. */}
        <div className="sticky top-0 z-20 flex items-center gap-3 border-b border-stone-200 bg-white px-4 py-3 lg:hidden">
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-label={t("menuLabel")}
            className="rounded-[4px] border border-stone-300 px-2.5 py-1.5 text-sm font-medium text-stone-700 transition hover:bg-stone-100 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
          >
            <span aria-hidden="true">☰</span>
          </button>
          <span className="truncate text-sm font-semibold text-stone-900">{t("appTitle")}</span>
        </div>
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-8 sm:px-6">{children}</main>
      </div>
    </div>
  );
}
