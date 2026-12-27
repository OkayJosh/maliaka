# Malaika — Design System & UI Architecture (`DESIGN.md`)

> **Status:** Canonical Design Paper (v1.0)
> **Benchmark Validated Against:** Live inspection of `https://www.firecrawl.dev/` (blueprint hairline architecture, tonal paper surfaces, neo-grotesque + monospace hierarchy, accessibility flags)
> **Brand Differentiation:** Malaika adopts the *structural discipline* of precision developer infrastructure—never cloning Firecrawl's orange (`#fa5d19`). Malaika owns **Signal Teal (`#0f766e`)** to signify freshness, live index integrity, and sovereign retrieval.

---

## 1. Visual Direction & Persona

**Persona:** *Precision Retrieval Instrument* — calm, verifiable, architectural, and unmistakably built for engineers and AI teams operating their own web index.

**Guiding Principles:**
1. **Hairline Blueprint Elevation over Heavy Shadows:** Organize views inside a crisp `1px` exposed structural grid on cool paper off-white (`#f9f9f9`). Elevate active surfaces with tonal contrast (`#ffffff`) and ultra-soft layered shadows—never bloated `25px–60px` blur shadows.
2. **Evidence & Freshness First:** Every search result, crawl seed, and recrawl job exposes machine-verifiable provenance (`domain`, `score`, `timing_ms`, `indexed_at`, `job_id`, `status`) in `Geist Mono` / `Roboto Mono` with `tabular-nums`.
3. **Single Disciplined Accent:** Use Signal Teal (`#0f766e`) sparingly for primary actions, active route markers, section tick indicators, and live index highlights. Never mix purple beta badges, neon blues, or generic indigo gradients (`#6366f1`).
4. **Restrained Weight Hierarchy:** Use font weights `400`, `450`, and `500` for almost everything—avoid shouting `700` bold headings everywhere. Let size, tracking, spacing, and mono labels establish hierarchy.

---

## 2. Color Tokens (`color-scheme: light`)

### Surfaces & Canvas
| Token | Value | Usage |
|---|---|---|
| `--bg-base` | `#f9f9f9` | Primary page canvas & sticky header backdrop |
| `--bg-subtle` | `#fbfbfb` | Secondary rails, blueprint cells, subtle strips |
| `--surface` | `#ffffff` | Result cards, command shells, console panels, inputs |
| `--surface-inset` | `#f4f5f5` | Nested metadata items, code/JSON blocks, inactive button fill |

### Ink & Neutral Alpha Ramp
| Token | Value | Contrast on `#ffffff` | Usage |
|---|---|---|---|
| `--ink` | `#262626` | `14.9:1` (AAA) | Headings, primary copy, active nav |
| `--ink-88` | `rgba(38, 38, 38, 0.88)` | `11.8:1` | Strong labels, result titles |
| `--ink-72` | `rgba(38, 38, 38, 0.72)` | `7.6:1` (AAA) | Snippets, body descriptions |
| `--ink-56` | `rgba(38, 38, 38, 0.56)` | `4.9:1` (AA) | Secondary metadata, timestamps, eyebrows |
| `--ink-40` | `rgba(38, 38, 38, 0.40)` | Decorative / placeholder | Input placeholders, dividers, empty icons |

### Structural Hairline Borders
| Token | Value | Usage |
|---|---|---|
| `--border-faint` | `#ededed` | Outer blueprint grid rails & horizontal rules |
| `--border-muted` | `#e8e8e8` | Card & input resting borders, table dividers |
| `--border-loud` | `#dadada` | Hover borders, active hairline separators |

### Signature Brand Accent — Signal Teal (`Malaika`)
| Token | Value | Usage |
|---|---|---|
| `--signal-100` | `#0f766e` | Primary CTA fill, active tab tick, focus ring base |
| `--signal-90` | `rgba(15, 118, 110, 0.90)` | Hover primary CTA |
| `--signal-24` | `rgba(15, 118, 110, 0.24)` | Active row border / focus ring halo |
| `--signal-12` | `rgba(15, 118, 110, 0.12)` | Subtle active badge border |
| `--signal-8` | `rgba(15, 118, 110, 0.08)` | Active nav pill / selected row tint |
| `--signal-4` | `rgba(15, 118, 110, 0.04)` | Soft highlight wash inside cards |

### Semantic Status Signals
| State | Text / Dot | Tinted Background | Tinted Border |
|---|---|---|---|
| `completed` (fresh/ok) | `#15803d` | `rgba(21, 128, 61, 0.08)` | `rgba(21, 128, 61, 0.20)` |
| `in_progress` (active) | `#0f766e` | `rgba(15, 118, 110, 0.08)` | `rgba(15, 118, 110, 0.22)` |
| `pending` (queued/SLA) | `#a16207` | `rgba(161, 98, 7, 0.08)` | `rgba(161, 98, 7, 0.22)` |
| `failed` / `expired` | `#b91c1c` | `rgba(185, 28, 28, 0.08)` | `rgba(185, 28, 28, 0.20)` |
| `skipped` | `#525252` | `rgba(38, 38, 38, 0.05)` | `rgba(38, 38, 38, 0.12)` |

---

## 3. Typography Pairing

- **Display & UI Sans:** `"Inter", system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif` (weights `400`, `500`, `600`; avoid heavy `700` outside rare wordmarks).
- **Technical / Monospace:** `"Geist Mono", "Roboto Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace` (weights `400`, `500`).
- **Numeric Precision:** Always apply `font-variant-numeric: tabular-nums` to scores, `timing_ms`, job IDs, timestamps, depths, and counts.

### Type Scale
| Role | Family | Size / Line-Height | Weight | Tracking | Example |
|---|---|---|---|---|---|
| Display Hero (`h1`) | Sans | `48px / 52px` (`clamp(2rem, 4.5vw, 3rem)`) | `500` | `-0.025em` | `Search the index you own.` |
| Section Heading (`h2`) | Sans | `28px / 34px` | `500` | `-0.015em` | `Recrawl control plane` |
| Panel Title (`h3`) | Sans | `18px / 24px` | `500` | `-0.01em` | `Latest recrawl jobs` |
| Body Copy | Sans | `15px / 24px` | `400` | `0` | Descriptions (`max-width: 66ch`) |
| Result Title | Sans | `16px / 22px` | `500` | `-0.005em` | Page title link |
| UI Control / Button | Sans | `14px / 20px` | `500` | `0` | `Search`, `Queue crawl`, `Refresh` |
| Section Index Marker | Mono | `12px / 16px` | `500` | `0.06em` | `[ 01 / 02 ] · SEARCH` |
| Metadata / Badge | Mono | `12px / 16px` | `400` | `0.02em` | `score 1.84`, `EN`, `24ms` |

---

## 4. Layout Architecture & Spatial Rhythm

- **Grid System:** `8px` spacing base (`4, 8, 12, 16, 24, 32, 48, 64`).
- **Container Frame:** Centered `1112px` inner container bounded on left and right by continuous `1px solid var(--border-faint)` vertical blueprint rails across desktop viewports.
- **Sticky Header (`64px` height):**
  - Full-width `1px solid var(--border-faint)` bottom rule on `rgba(249, 249, 249, 0.92)` with subtle `backdrop-filter: blur(8px)`.
  - Left: minimal geometric mark + `Malaika` wordmark (`font-weight: 500`, small mono `beta` tag).
  - Right: flat single-row nav links (`Search`, `Recrawl Ops`) with crisp underline/border active state—no bulky pill clouds.
- **Radii (Instrument Scale):**
  - Inputs & primary/secondary buttons: `8px`–`10px`
  - Command bar, cards, modals: `12px`–`16px`
  - Status chips & mono metadata tags: `6px` or `999px` (compact `2px 8px` padding)
- **Elevation:**
  - Resting surface: `1px solid var(--border-muted)` + `box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03)`
  - Elevated floating dropdown / popover: `1px solid var(--border-loud)` + `0 12px 28px -8px rgba(0, 0, 0, 0.08), 0 4px 10px -2px rgba(0, 0, 0, 0.04)`
  - Primary button tactile depth: `box-shadow: inset 0 -2px 0 rgba(0, 0, 0, 0.14), 0 1px 2px rgba(15, 118, 110, 0.22)`
- **Responsive Breakpoints:**
  - Desktop (`>= 1024px`): Two-column control plane grid (`1fr 1fr`), full `1112px` blueprint frame.
  - Tablet (`640px – 1023px`): Single-column stacked panels, compact header padding.
  - Mobile (`< 640px`): Edge-to-edge hairlines, stacked form inputs/buttons, readable `16px` input font to prevent iOS zoom.

---

## 5. Page-by-Page Component Anatomy

### View 1: Search (`/`)
- **Section Index Strip:** Left-ticked mono marker `[ 01 / 02 ] · SEARCH` with subtle right-aligned index status readout (e.g., `BM25 · live`).
- **Focused Hero (Pre-query):** Calm vertical rhythm (never cramped, never cartoonish blue logo block):
  - Crisp `h1`: `"Search the index you own."`
  - Concise subtitle (`max-width: 56ch`): `"Fast, deterministic retrieval across your crawled domains with full provenance and freshness metadata."`
  - **Unified Command Search Bar** (`max-width: 680px`): clean `#ffffff` surface, `12px` radius, `1px solid var(--border-muted)` border (teal ring on `:focus-within`), leading search icon, query input, inline `<kbd>/</kbd>` shortcut hint, clear `×` button, and compact `Search` button (`--signal-100`).
  - Optional floating typeahead dropdown (`aria-live` announcements, arrow-key navigation, highlighted row in `--signal-4`).
- **Results State (Compact Header Shift):** Once a query runs, the search bar sits cleanly at the top inside the blueprint column.
  - **Summary Bar:** Mono stats row (`10 results · 23ms · query "climate pledge"`).
  - **Result Cards:** Clean hairline-separated horizontal list (not giant bubbly drop-shadow boxes). Each result shows:
    - Top line: favicon/dot + `domain` (teal) + full truncated URL path (muted mono)
    - Title: crisp `16px` `#262626` link (`underline` on hover)
    - Snippet: `14px–15px` `rgba(38,38,38,0.72)`, `line-height: 1.6`, `max-width: 68ch`
    - Footer metadata row (mono, `tabular-nums`): `score 1.84`, `EN`, `indexed Dec 26, 2026`
- **Empty State:** Dashed `1px solid var(--border-loud)` panel with query tips rendered in crisp mono examples (`"climate pledge"`, `site:example.com`).

### View 2: Recrawl Ops Control Plane (`/ops/recrawl`)
- **Section Index Strip:** `[ 02 / 02 ] · RECRAWL OPS`
- **Top Control Row (`2-column` hairline-divided grid):**
  - Left cell: **Request Recrawl** — eyebrow, concise title, URL input + Signal Teal submit button (`Request re-crawl`), mono SLA notes (`avg queue < 2m · expires 24h`).
  - Right cell: **Queue Seed Crawl** — eyebrow, concise title, URL input + Charcoal (`#262626`) secondary-primary submit button (`Queue crawl`), mono frontier notes (`auto-deduped · domain-capped`).
- **Bottom Inspection Row (`2-column` split):**
  - Left card: **Recrawl Jobs** (header + compact `Refresh` ghost button, scrollable hairline-bordered job rows with URL, semantic `StatusChip`, mono timestamp, selected teal-accent rail) + embedded **Job Lifecycle Detail** grid (`id`, `url`, `created`, `started`, `completed`, `error`).
  - Right card: **Crawl Frontier Queue** (matching hairline rows + `CrawlJobDetail` audit grid including `depth`, `last_discovered_at`, `last_crawled_at`, `error_message`).

---

## 6. Interaction States & Accessibility Requirements

- **Focus Rings:** Never use bare `outline: none`. Apply `:focus-visible { outline: 2px solid var(--signal-100); outline-offset: 2px; }` on all interactive elements and subtle ring halo (`0 0 0 3px var(--signal-12)`) on `.typeahead-field:focus-within`.
- **Keyboard Ergonomics:**
  - `/` focuses the search input on `/`.
  - `ArrowUp` / `ArrowDown` navigate typeahead suggestions; `Escape` dismisses suggestions; `Enter` submits.
- **Live Announcements:** Wrap search result counts, loading text, error banners, and queue confirmation messages in `aria-live="polite"` (or `role="alert"` for errors).
- **Transitions:** `150ms cubic-bezier(0.2, 0.8, 0.2, 1)` on hover, focus, border, and background states.
- **Reduced Motion:** Respect `@media (prefers-reduced-motion: reduce)` by disabling smooth transitions/animations globally.
- **Color Scheme & Forms:** Set `color-scheme: light;` on `:root`; ensure `16px` minimum input font size on mobile; keep touch targets `>= 40px` tall.
- **Dialogs (future modals):** Use native `<dialog closedby="any">` with backdrop-click fallback.
