# Design contract — MI Risk Assessment

Direction: **the printed chart.** The product is a clinical decision-support
tool; clinicians trust documents — lab reports, ECG strips, chart face
sheets. The UI borrows that vernacular: ink on warm paper, ruled forms,
stamped labels, mono numerals, and chart blue used only to flag risk.

This contract governs the app (all routes). The `/preview` mocks
prototyped it first; the live pages adopted it at sign-off — the shared
primitives live in `components/chart.tsx`.

## Palette (roles, not decoration)

| Token | Hex | Role |
|---|---|---|
| Paper | `#FBFAF7` | App background (warm near-white, never cream) |
| Document | `#FFFFFF` | Card/document surfaces |
| Ink | `#1C1917` | Text and chrome: headings, buttons, tabs, stamps |
| Ink-soft | stone-500/400 | Secondary text, labels |
| Rule | stone-200 | Hairline borders and dividers |
| ECG blue | `#1D4ED8` | Risk marks ONLY: score, trace, CI marker, high priority, abnormal flags |
| Status amber | amber-700/800 | Mock/attention stamps, moderate priority |
| Signal red | red-600/700 | Conventional signals ONLY: error text, required-field asterisk, the record button |

Rules: blue never colors chrome (no blue buttons/links) — it flags data.
Red is not an accent: it survives only as conventional signals (errors,
the required-field asterisk, the record button). Green is reserved for
future "in-range" lab flags. No gradients, no glassmorphism, no accent
color on decorative elements.

## Type

- **IBM Plex Sans** — UI text (loaded via next/font/google).
- **IBM Plex Mono** — data: scores, timestamps, IDs, measurements, slugs.
- Section labels: 11px semibold, uppercase, +0.14em tracking (chart-stamp
  language). Never set whole paragraphs in caps or mono.
- Scale: 24–36px page/hero titles, 14px body, 13–11px data/labels.

## Surfaces and structure

- Documents: white, `rounded-md`, 1px stone-200 border, **no shadows**.
- Section headers: stamp-style label row, floating — no rule beneath.
- Rules are rare and structural: document frames, the sidebar edge, the
  face-sheet band. No dividers between rows, disclosures or blocks —
  spacing carries the grouping.
- Page: paper background, content column max-w-6xl.
- Density over decoration: tighter rows, tabular data, real hierarchy.

## Components

- **Stamp**: small-caps mono tag, squared (3px), outlined ink — for types,
  statuses, badges. Tones: ink, amber, blue — outlined, not filled pastels.
- **Tabs/buttons**: squared 4px; active = ink fill, white text; primary
  button = ink fill; secondary = ink outline. No pills, no `＋` glyphs.
- **Switch**: squared track (3px), ink fill when on, stone thumb — the
  toggle counterpart of the ink buttons (risk panel's model comparison).
- **Section accordion**: label + disclosure chevron on a hairline rule.
- **ECG strip**: inline SVG rhythm strip (blue trace on faint blue grid) —
  the signature detail, used once per page at most. The live risk panel
  dropped it as pure decoration; only the `/preview` design mocks still
  show it.

## Accessibility

- AA contrast on all text; `focus-visible` rings in ink on all
  interactives; motion respects `prefers-reduced-motion`.

## Do not

- Add new hues without a role. Color = semantics (risk, status, in-range).
- Use Tailwind's slate family (cool) — the neutrals are warm (stone).
- Decorate with the accent color; blue flags, it never frames.
