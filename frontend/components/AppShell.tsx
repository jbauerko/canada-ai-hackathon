"use client";

/**
 * App shell: the patient sidebar beside the page content. On lg+ the
 * sidebar is a static column that collapses (a compact top bar with the
 * hamburger takes over, as on small screens) and resizes by dragging its
 * right edge; on small screens it is a slide-over drawer. Geometry
 * (width, collapsed) persists in localStorage, restored after mount —
 * SSR renders the defaults, so there is no hydration mismatch.
 *
 * The sidebar content arrives as a render prop receiving the drawer's
 * `close` callback, so navigating (selecting a patient, starting a new
 * one) dismisses the drawer on mobile and is a no-op on desktop.
 *
 * An optional `footer` renders as a universal bottom band: full page
 * width, superseding the sidebar, which ends above it.
 */

import { useEffect, useState, useSyncExternalStore, type CSSProperties, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { useI18n } from "@/lib/i18n";

const UI_STORAGE_KEY = "sidebar-ui-v1";
const DEFAULT_WIDTH = 288;
const MIN_WIDTH = 240;
const MAX_WIDTH = 460;

// --- Sidebar geometry store (module-level external store) -----------------------
// localStorage is client-only external state, read through useSyncExternalStore
// (the same pattern as the open-case store in app/page.tsx): the server renders
// the defaults, the real client value takes over right after hydration — no
// setState-in-effect, no hydration mismatch. Writes go through setGeometry
// (persist + notify) from event handlers only.

type Geometry = { width: number; collapsed: boolean };
const DEFAULT_GEOMETRY: Geometry = { width: DEFAULT_WIDTH, collapsed: false };

const clampWidth = (px: number) => Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, px));

function parseGeometry(raw: string | null): Geometry {
  if (!raw) return DEFAULT_GEOMETRY;
  try {
    const parsed = JSON.parse(raw) as Partial<Geometry>;
    return {
      width: typeof parsed.width === "number" ? clampWidth(parsed.width) : DEFAULT_WIDTH,
      collapsed: parsed.collapsed === true,
    };
  } catch {
    // Corrupt entry: keep the defaults.
    return DEFAULT_GEOMETRY;
  }
}

let geometryCache: { raw: string | null; value: Geometry } | null = null;

/** Client snapshot, cached per raw string so the object reference stays stable. */
function getGeometry(): Geometry {
  const raw = window.localStorage.getItem(UI_STORAGE_KEY);
  if (!geometryCache || geometryCache.raw !== raw) {
    geometryCache = { raw, value: parseGeometry(raw) };
  }
  return geometryCache.value;
}

const geometryListeners = new Set<() => void>();

function subscribeGeometry(callback: () => void): () => void {
  geometryListeners.add(callback);
  // Another tab changed the geometry.
  window.addEventListener("storage", callback);
  return () => {
    geometryListeners.delete(callback);
    window.removeEventListener("storage", callback);
  };
}

/** Write-through: persist and re-render in one step (event handlers only). */
function setGeometry(next: Geometry): void {
  try {
    window.localStorage.setItem(UI_STORAGE_KEY, JSON.stringify(next));
  } catch {
    // Storage blocked: the layout still works for this session.
  }
  geometryCache = { raw: JSON.stringify(next), value: next };
  geometryListeners.forEach((listener) => listener());
}

export function AppShell({
  sidebar,
  footer,
  children,
}: {
  /** Render prop: receives the callback that closes the mobile drawer. */
  sidebar: (close: () => void) => ReactNode;
  /** Universal bottom band: rendered full-width below the sidebar and content. */
  footer?: ReactNode;
  children: ReactNode;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [dragging, setDragging] = useState(false);
  const geometry = useSyncExternalStore(subscribeGeometry, getGeometry, () => DEFAULT_GEOMETRY);
  const close = () => setOpen(false);

  const collapse = () => setGeometry({ ...geometry, collapsed: true });
  const expand = () => {
    setGeometry({ ...geometry, collapsed: false });
    setOpen(true); // also opens the mobile drawer
  };
  // The sidebar is flush with the viewport's left edge, so the pointer's x is the width.
  const endResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.currentTarget.releasePointerCapture(event.pointerId);
    setDragging(false);
    setGeometry({ ...geometry, width: clampWidth(event.clientX) });
  };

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
    <div
      className={`flex min-h-dvh flex-col lg:h-dvh lg:overflow-hidden ${dragging ? "select-none" : ""}`}
    >
      {/* Backdrop: click to close (mobile drawer only) */}
      {open && (
        <div
          className="fixed inset-0 z-30 bg-stone-900/40 lg:hidden"
          onClick={close}
          aria-hidden="true"
        />
      )}
      {/* Board row: the sidebar and the content stop here — the universal
          footer below supersedes the sidebar, spanning the full page width. */}
      <div className="flex flex-1 lg:min-h-0">
        <aside
          className={`fixed inset-y-0 left-0 z-40 flex w-72 shrink-0 flex-col border-r border-stone-200 bg-white transition-transform duration-150 lg:sticky lg:top-0 lg:z-auto lg:h-full lg:w-[var(--sidebar-w)] lg:translate-x-0 ${
            geometry.collapsed ? "lg:hidden" : ""
          } ${open ? "translate-x-0" : "-translate-x-full"}`}
          style={{ "--sidebar-w": `${geometry.width}px` } as CSSProperties}
        >
          {/* Collapse (desktop): the shell owns the geometry; the content is a render prop. */}
          <button
            type="button"
            onClick={collapse}
            aria-label={t("sidebarCollapse")}
            className="absolute right-2 top-2 z-10 hidden rounded-[4px] p-1.5 text-stone-400 transition hover:bg-stone-100 hover:text-stone-900 focus:outline-none focus:ring-2 focus:ring-stone-900/20 lg:inline-flex"
          >
            {/* Panel toggle: a rectangle with its left column marked. */}
            <svg
              xmlns="http://www.w3.org/2000/svg"
              fill="none"
              viewBox="0 0 24 24"
              strokeWidth={1.5}
              stroke="currentColor"
              aria-hidden="true"
              className="h-4 w-4"
            >
              <rect x="3" y="3" width="18" height="18" rx="1.5" />
              <path d="M9 3v18" />
            </svg>
          </button>
          {sidebar(close)}
          {/* Drag-to-resize (desktop). */}
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label={t("sidebarResize")}
            onPointerDown={(event) => {
              event.preventDefault();
              event.currentTarget.setPointerCapture(event.pointerId);
              setDragging(true);
            }}
            onPointerMove={(event) => {
              if (dragging) setGeometry({ ...geometry, width: clampWidth(event.clientX) });
            }}
            onPointerUp={endResize}
            className={`absolute inset-y-0 right-0 hidden w-1.5 cursor-col-resize touch-none lg:block ${
              dragging ? "bg-stone-300" : "hover:bg-stone-200"
            }`}
          />
        </aside>
        <div className="flex min-w-0 flex-1 flex-col lg:min-h-0">
          {/* Compact top bar: opens the drawer on mobile, and re-expands the
              collapsed sidebar on desktop (where it hides once expanded). */}
          <div
            className={`sticky top-0 z-20 flex items-center gap-3 border-b border-stone-200 bg-white px-4 py-3 ${
              geometry.collapsed ? "" : "lg:hidden"
            }`}
          >
            <button
              type="button"
              onClick={expand}
              aria-label={t("menuLabel")}
              className="rounded-[4px] border border-stone-300 px-2.5 py-1.5 text-sm font-medium text-stone-700 transition hover:bg-stone-100 focus:outline-none focus:ring-2 focus:ring-stone-900/20"
            >
              <span aria-hidden="true">☰</span>
            </button>
            <span className="truncate text-sm font-semibold text-stone-900">{t("appTitle")}</span>
          </div>
          <main className="mx-auto w-full flex-1 px-4 py-8 sm:px-6 lg:flex lg:h-full lg:min-h-0 lg:flex-col lg:overflow-hidden lg:py-4">{children}</main>
        </div>
      </div>
      {footer && (
        <div className="shrink-0 border-t border-stone-200 px-4 py-3 sm:px-6">
          {footer}
        </div>
      )}
    </div>
  );
}
