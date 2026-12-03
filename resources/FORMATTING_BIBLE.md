# UI & Selection Formatting Bible — Academic Artifact Research Database

> **Reference Standard:** The **Data Gallery** ([SearchPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/SearchPage.jsx), [FilterSidebar.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/FilterSidebar.jsx), [ArtifactGrid.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ArtifactGrid.jsx))
> **Connected Memory:** [MEMORY.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/MEMORY.md) · [ui_and_formatting.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/memory/ui_and_formatting.md) · [lessons_and_invariants.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/memory/lessons_and_invariants.md)
> **Governing Rules:** [security-rules.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/rules/security-rules.md) · [api-response-rule.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/rules/api-response-rule.md)

This document is the canonical design, layout, and interaction specification for every public and administrative view in the Academic Artifact Research Database (React 19, Vite 7, Tailwind CSS v4). All future UI work and visual alignment PRs must conform to these standards.

---

## 1. North Star & Design Philosophy (The Data Gallery Standard)

The **Data Gallery** ([SearchPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/SearchPage.jsx), [FilterSidebar.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/FilterSidebar.jsx), [ArtifactGrid.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ArtifactGrid.jsx)) sets the visual benchmark for the application:
- **Calm Archival Canvas:** Neutral `bg-gray-50` workspace background lets historical photography and museum typography stand out without visual noise.
- **Crisp Card Surfaces:** Elevated `bg-white rounded-lg border border-gray-200 shadow-sm` containers establish clean boundaries and scannable spacing.
- **Clear Hierarchy:** Distinct overline labels, balanced metadata rows, and bounded tag pills prevent dense scholarly data from feeling cluttered.
- **Unmistakable State & Mirroring:** Active filters (`0–899 CE`, `Map Selection`, tags, search text) are visibly marked in place and mirrored in an `Active:` summary strip with explicit removal controls.

### The 5 Core UI Laws

1. **The 3-Cue Selection Law (WCAG 1.4.1 & 1.4.11):**
   Every selected, active, or toggled element MUST combine at least **three** simultaneous visual cues, backed by its semantic HTML/ARIA attribute (`aria-current="page"`, `aria-pressed`, or `:checked`):
   - **(a) Surface tint:** e.g., `bg-blue-50` or `bg-blue-50/80`.
   - **(b) Border or indicator contrast (`>= 3:1`):** e.g., `border-blue-500` or `ring-1 ring-inset ring-blue-200` / `ring-2 ring-blue-500/20`.
   - **(c) Shape, glyph, or typographic weight:** e.g., leading `✓`, `Selected` pill badge, active segmented card lift, or `font-semibold`.
   Never rely on color alone to communicate selection, and **never** dim unselected content cards with reduced `opacity` (such as `opacity-85`).

2. **Surface Calm & Elevation Discipline:**
   Maintain a strict four-tier surface hierarchy:
   - **Viewport Canvas:** `bg-gray-50`
   - **Primary Cards, Inputs & Panels:** `bg-white border border-gray-200 rounded-lg shadow-sm`
   - **Scholarly Callouts (`Caption`, `Active Image Provenance`, `Additional Recorded Facts`):** `bg-slate-50 border border-slate-200 rounded-lg`
   - **Dark Inspection Chrome:** `bg-slate-950` / `bg-slate-900` reserved exclusively for [ImageLightbox.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ImageLightbox.jsx) and modal `::backdrop` overlays.

3. **Single-Purpose Semantic Hues:**
   Every color family has one fixed job across all pages. Eliminate ad-hoc rainbow navigation links (`purple-*` in [Layout.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/Layout.jsx) and [DiscoveryPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/DiscoveryPage.jsx)), mixed `green-*` vs `emerald-*` CTAs (`green-600` in [ReviewPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/ReviewPage.jsx)), and unmotivated `slate-*` vs `gray-*` control clashes.

4. **Viewport & Scroll Integrity (`INV-UI-03`):**
   Inside [Layout.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/Layout.jsx) (`h-screen flex-col`, outlet wrapper `flex-1 min-h-0 overflow-hidden`), scrollable `<main>` elements MUST remain **block scroll containers** (`flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6`). Never apply `flex flex-col` directly on `<main>` over `overflow-hidden` child cards, which causes Flexbox `min-height: auto -> 0` clipping.

5. **Native Platform Primitives First:**
   Use native `<dialog>` with `showModal()` and `closedby="any"` (+ Safari light-dismiss fallback) for modals ([ConfirmDialog.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ConfirmDialog.jsx), [ImageLightbox.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ImageLightbox.jsx), [ReviewShortcutKey.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ReviewShortcutKey.jsx)); native `<progress>` spinners and progress bars styled in [index.css](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/index.css); `<search>` landmarks; CSS `accent-color` (`accent-blue-600`); `:has(:checked)` (`has-[:checked]:*`); and `:focus-visible`.

---

## 2. Design Tokens & Semantic Color System (Tailwind CSS v4)

### 2.1 Surface, Border & Text Tokens

| Role | Canonical Tailwind Classes | Usage |
| :--- | :--- | :--- |
| **App Canvas** | `bg-gray-50` | Page `<main>` background, Filter Sidebar (`FilterSidebar.jsx`), Review action bar |
| **Primary Surface** | `bg-white border border-gray-200 rounded-lg shadow-sm` | Artifact cards, forms, search/control toolbars, empty states |
| **Top Header** | `shrink-0 bg-white border-b border-gray-200 shadow-sm` (`px-6 py-2.5` primary + `bg-slate-50 border-t border-gray-200 px-6 py-1.5` admin sub-bar) | Sticky application header in `Layout.jsx` |
| **Filter Sidebar** | `w-64 bg-gray-50 border-r border-gray-200 p-4 overflow-y-auto h-full` | Persistent faceted sidebar in `FilterSidebar.jsx` |
| **Scholarly Callout** | `bg-slate-50 border border-slate-200 rounded-lg p-4` | Assembled captions, recorded facts (`ReviewPage`), provenance summaries |
| **Media Well** | `bg-gray-100 border border-gray-200` | Image frames, loading skeletons, pending-upload placeholders |
| **Dark Inspection Chrome** | `bg-slate-950 text-white border border-slate-700` | `ImageLightbox` modal surface (`bg-slate-900` for its header/footer) |
| **Primary Text** | `text-gray-900` | Headings, artifact titles, input values, primary labels |
| **Secondary Text** | `text-gray-600` (body) / `text-gray-700` (form labels) | Descriptions, metadata values, form field labels |
| **Muted / Helper Text** | `text-gray-500` | Dates, field hints, result counts, metadata keys (`dt`) |
| **Section Divider** | `border-t border-gray-200` (major) / `border-gray-100` (subtle) | Form groups, card footers, modal footers |

### 2.2 Semantic Color Palette

| Hue Family | Reserved Semantic Purpose | Canonical Token Examples |
| :--- | :--- | :--- |
| **Blue** (`blue-50`..`blue-800`) | Primary brand CTA, active nav item, selected controls/cards, `:focus-visible` outlines, search query pill, passive artifact tags, `accent-blue-600` | Active nav: `bg-blue-50 text-blue-700 ring-1 ring-inset ring-blue-200`; Card tags: `bg-blue-50 text-blue-700 border-blue-100`; Search pill: `bg-blue-100 text-blue-800 border-blue-200`; Primary button: `bg-blue-600 hover:bg-blue-700 text-white` |
| **Emerald** (`emerald-50`..`emerald-950`) | Map cluster/site selections, positive commit actions (`Accept`, `Import Selected`), polite `role="status"` success banners, high-confidence worker matches | Map card: `bg-emerald-50 border-emerald-200 text-emerald-950`; Map pill: `bg-emerald-100 text-emerald-900 border-emerald-200`; Commit button: `bg-emerald-600 hover:bg-emerald-700 text-white`; Success banner: `bg-emerald-50 border-emerald-200 text-emerald-900` |
| **Indigo** (`indigo-50`..`indigo-900`) | Active taxonomy/tag filter pills and curated taxonomy presets | Active tag pill: `bg-indigo-100 text-indigo-800 border-indigo-200`; Preset chip: `bg-indigo-50 text-indigo-800 border-indigo-200` (active: `bg-indigo-600 text-white border-indigo-600`) |
| **Amber** (`amber-50`..`amber-900`) | Chronology / active year-range pills, medium-confidence matches, previously rejected / filtered telemetry warnings | Year pill: `bg-amber-100 text-amber-800 border-amber-200`; Warning card: `bg-amber-50 border-amber-200 text-amber-900` |
| **Red** (`red-50`..`red-950`) | Destructive actions (`Delete`, `Deny`, `Reject`, `Cancel Search`), global `Reset all`, `role="alert"` error banners, validation errors | Solid destructive: `bg-red-600 hover:bg-red-700 text-white`; Tonal destructive: `bg-red-50 hover:bg-red-100 text-red-700 border border-red-200`; Alert: `bg-red-50 border-red-200 text-red-800` |
| **Purple** *(Retired)* | **Do not use** on navigation links or CTAs | Replace `text-purple-600` / `bg-purple-50` in [Layout.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/Layout.jsx) and [DiscoveryPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/DiscoveryPage.jsx) with neutral/blue navigation tokens |

### 2.3 Typography & Numeric Formatting

| Element | Canonical Classes | Notes |
| :--- | :--- | :--- |
| **Hero Title** | `text-4xl sm:text-5xl md:text-6xl font-extrabold text-gray-900 tracking-tight` | Reserved exclusively for [LandingPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/LandingPage.jsx) |
| **Page Title (`<h1>`)** | `text-2xl font-bold text-gray-900 tracking-tight` | Standard across `ObjectPage`, `EditObjectPage`, `DiscoveryPage`, `ReviewPage`, `MapPage`, `LoginPage` (one `<h1>` per page) |
| **Section Heading (`<h2>`)** | `text-lg font-semibold text-gray-800` | Results counts (`Search Results (N)`), form sections, sidebar header |
| **Card / Item Title (`<h3>`)** | `text-base font-semibold text-gray-900` | `ArtifactCard` title (`line-clamp-2`), candidate card header |
| **Overline / Group Label** | `text-xs font-semibold uppercase tracking-wider text-gray-500` | `Active:`, `Caption`, `Active Image Provenance`, `Additional Recorded Facts` |
| **Body & Form Control Text** | `text-sm text-gray-900` (control) / `text-sm text-gray-600 leading-relaxed` (prose) | Default readable scale across inputs, selects, buttons, and descriptions |
| **Metadata Key-Value** | `text-xs text-gray-600` (`dt`: `font-medium text-gray-700`) | Compact card details (`Location:`, `Collection:`, `Material:`) |
| **Numeric Counters & Timers** | `tabular-nums` | Live counters, progress percentages, elapsed timers |
| **Shortcut Keycaps (`<kbd>`)** | `px-1.5 py-0.5 text-[11px] font-mono font-semibold bg-white text-gray-800 border border-gray-300 rounded-md shadow-2xs` | Unified across `ReviewShortcutKey.jsx` and `ReviewPage.jsx` |

> [!IMPORTANT]
> **Year `0 CE` Preservation (`INV-UI-01`):** Historical year `0` and coordinate `0` are valid data values, never falsy emptiness. Always guard numeric UI values with `val !== null && val !== undefined && val !== ''` and bind inputs with nullish coalescing (`value={val ?? ''}`). Negative years denote BCE (e.g., `-3000` = 3000 BCE).

### 2.4 Corner Radius & Shadow Scale

| Tier | Token | Usage |
| :--- | :--- | :--- |
| **Modal / Top-Layer Dialog** | `rounded-xl shadow-2xl` | `ConfirmDialog`, `ImageLightbox`, `ReviewShortcutKey` dialog |
| **Standard Surface & Control** | `rounded-lg` (`shadow-sm` on cards, `shadow-2xs` on inputs) | All cards, alerts, inputs, `<select>`, `<textarea>`, and standard buttons. Retire bare `rounded` and mixed `rounded-md` on primary inputs/buttons. |
| **Dense Inline Chrome** | `rounded-md` | `<kbd>` caps, segmented inner items, small thumbnail cards, tight sidebar rows |
| **Pills & Badges** | `rounded-full` | Active filter pills, artifact tags, status chips, map cluster badges |

---

## 3. The Selection & Marking Taxonomy (8 Canonical Patterns)

Every interactive selection across the site maps to one of these 8 patterns. Each pattern enforces the **3-Cue Selection Law** (surface tint + high-contrast border/ring + shape/glyph/weight) and explicit keyboard `:focus-visible` visibility.

| # | Pattern | HTML / ARIA Contract | Unselected | Hover | Selected (3-Cue) | Reference File(s) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **3.1** | Top Navigation Link | `<NavLink>` (`aria-current="page"`) | `text-gray-600` | `hover:text-gray-900 hover:bg-gray-100` | `bg-blue-50 text-blue-700 font-semibold ring-1 ring-inset ring-blue-200` | `Layout.jsx` |
| **3.2** | Toggle / Preset Button | `<button type="button" aria-pressed>` | `bg-white border-gray-300 text-gray-700` | `hover:bg-gray-50 hover:border-gray-400` | `bg-blue-50 border-blue-500 text-blue-800 font-semibold` + leading `✓` | `FilterSidebar.jsx`, `DiscoveryPage.jsx` |
| **3.3** | Segmented Switcher | `role="group"` + `aria-pressed` | `text-gray-600 bg-transparent` | `hover:text-gray-900` | `bg-white text-gray-900 font-semibold shadow-xs ring-1 ring-gray-200` | `DiscoveryPage.jsx` |
| **3.4** | Checkbox / Radio Row | Native `<input>` + `has-[:checked]` | `bg-white border-gray-200` | `hover:bg-gray-50 hover:border-gray-300` | `has-[:checked]:bg-blue-50/80 has-[:checked]:border-blue-500 has-[:checked]:text-blue-950` + checked glyph | `FilterSidebar.jsx`, `DiscoveryPage.jsx` |
| **3.5** | Multi-Select Candidate Card | Checkbox + `has-[:checked]` on `<article>` | `bg-white border-gray-200 opacity-100` | `hover:border-gray-300` | `bg-blue-50/25 border-blue-500 ring-2 ring-blue-500/20` + `Selected` badge | `DiscoveryPage.jsx` |
| **3.6** | Active Filter Pill & Strip | Dismissible pill (`24×24px` `×`) | *(Only shown when active)* | Close button darkens (`hover:bg-black/5`) | Domain tint + border (`blue`/`emerald`/`indigo`/`amber`) + `Active:` prefix | `SearchPage.jsx`, `FilterSidebar.jsx` |
| **3.7** | Media Thumbnail Strip | `<button type="button" aria-pressed>` | `border-gray-200 bg-white` | `hover:border-gray-400` | `border-blue-600 ring-2 ring-blue-500/30 bg-blue-50/30` + bold ID & active tag | `ObjectPage.jsx`, `ReviewPage.jsx` |
| **3.8** | Map Cluster & Site Marker | Keyboard-focusable Leaflet marker | `.map-cluster-badge` (`#1d4ed8`..`#3730a3`) | `scale(1.08)` + `#1e3a8a` | `3px solid #ffffff` + `0 0 0 4px rgba(...)` halo -> emerald `Map Selection` card | `MapVisualizer.jsx`, `index.css` |

### 3.1 Primary & Admin Top Navigation (`Layout.jsx`)
Replace plain `<Link>` tags in `<nav>` with React Router `<NavLink>` so the active route emits `aria-current="page"`. Keep public routes (`<nav aria-label="Primary">`) and right-side utility controls (`Contact`, user badge, `Logout` / `Admin Login`) on a clean single primary bar, and render staff routes inside a dedicated conditional second-tier `<nav aria-label="Admin">` sub-bar (`bg-slate-50 border-t border-gray-200 px-6 py-1.5`) with an `Admin` overline label instead of overflowing the primary bar or assigning different rainbow colors to every link. Add `whitespace-nowrap` to `navLinkClass` and header controls so labels never wrap mid-phrase.

```jsx
const navLinkClass = ({ isActive }) =>
  `whitespace-nowrap px-3 py-1.5 rounded-lg text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
    isActive
      ? 'bg-blue-50 text-blue-700 font-semibold ring-1 ring-inset ring-blue-200'
      : 'text-gray-600 font-medium hover:text-gray-900 hover:bg-gray-100'
  }`;
```

- **Contrast & Forced Colors:** Under `@media (forced-colors: active)`, ensure `[aria-current="page"]` adds `outline: 2px solid Highlight` so active state remains visible without background fills.

### 3.2 Toggle & Preset Buttons (`FilterSidebar.jsx`, `DiscoveryPage.jsx`)
Every toggleable filter button (such as `Filter to 0–899 CE Focus`, era buttons, and worker presets) MUST expose `aria-pressed={isActive}` and prepend a `✓` glyph (`aria-hidden="true"`) when pressed:

```jsx
<button
  type="button"
  onClick={handleToggleFocusPeriod}
  aria-pressed={isFocusPeriodActive}
  className={`w-full px-3 py-2 text-xs rounded-lg border transition-colors text-left inline-flex items-center gap-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
    isFocusPeriodActive
      ? 'bg-blue-50 border-blue-500 text-blue-800 font-semibold shadow-2xs'
      : 'bg-white border-gray-300 text-gray-700 font-medium hover:bg-gray-50 hover:border-gray-400'
  }`}
>
  <span aria-hidden="true" className="w-3.5 text-center">
    {isFocusPeriodActive ? '✓' : '○'}
  </span>
  <span>{isFocusPeriodActive ? '0–899 CE Focus Active' : 'Filter to 0–899 CE Focus'}</span>
</button>
```

### 3.3 Segmented Filter / Mode Switchers (`DiscoveryPage.jsx`)
Mutual-exclusion view filters (e.g., `All Results (N)` vs. `High Confidence Only (M)`) MUST sit inside a recessed segmented track rather than competing with standalone primary buttons:

```jsx
<div
  role="group"
  aria-label="Filter candidates by worker confidence"
  className="inline-flex items-center p-1 rounded-lg bg-gray-100 border border-gray-200 gap-1"
>
  <button
    type="button"
    aria-pressed={confidenceFilter === 'all'}
    onClick={() => setConfidenceFilter('all')}
    className={`px-3 py-1 text-xs rounded-md transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
      confidenceFilter === 'all'
        ? 'bg-white text-gray-900 font-semibold shadow-xs ring-1 ring-gray-200'
        : 'text-gray-600 font-medium hover:text-gray-900'
    }`}
  >
    All Results ({candidates.length})
  </button>
  <button
    type="button"
    aria-pressed={confidenceFilter === 'high'}
    onClick={() => setConfidenceFilter('high')}
    className={`px-3 py-1 text-xs rounded-md transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
      confidenceFilter === 'high'
        ? 'bg-white text-emerald-800 font-semibold shadow-xs ring-1 ring-emerald-200'
        : 'text-gray-600 font-medium hover:text-gray-900'
    }`}
  >
    {confidenceFilter === 'high' ? '✓ ' : ''}High Confidence ({highConfidenceCandidates.length})
  </button>
</div>
```

### 3.4 Checkbox & Radio Rows (`FilterSidebar.jsx`, `DiscoveryPage.jsx`)
Set `accent-color: #2563eb` (`accent-blue-600`) globally on `body` in [index.css](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/index.css) (alongside `color-scheme: light`), and style option containers reactively with Tailwind v4 `has-[:checked]:*` so selection state is driven by the native `:checked` pseudo-class without duplicate wrapper classes:

- **Compact Tag Row (`FilterSidebar.jsx`):**
  ```jsx
  <label className="flex items-center gap-2.5 cursor-pointer px-2 py-1.5 rounded-md border border-transparent hover:bg-gray-100 has-[:checked]:bg-blue-50 has-[:checked]:border-blue-200 has-[:checked]:text-blue-900 has-[:checked]:font-medium transition-colors">
    <input
      type="checkbox"
      checked={isSelected}
      onChange={() => handleTagChange(tag)}
      className="h-4 w-4 rounded border-gray-300 text-blue-600 accent-blue-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600"
    />
    <span className="text-sm truncate">{tag}</span>
  </label>
  ```
- **Rich Radio / Checkbox Card (`DiscoveryPage.jsx` Focus Mode & Museums):**
  Apply `p-3.5 rounded-lg border border-gray-200 bg-white hover:border-gray-300 transition-colors has-[:checked]:border-blue-500 has-[:checked]:bg-blue-50/70 has-[:checked]:ring-1 has-[:checked]:ring-blue-200`. Pair with explicit `htmlFor={id}` on `<label>`.

### 3.5 Multi-Select Candidate Cards (`DiscoveryPage.jsx`)
- **Ban Opacity Dimming:** Unselected cards MUST stay at `opacity-100` (`bg-white border border-gray-200 hover:border-gray-300 shadow-sm`) so metadata and thumbnails remain readable at WCAG `>= 4.5:1` contrast.
- **3-Cue Selected State:** When checked, apply `border-blue-500 bg-blue-50/25 ring-2 ring-blue-500/20 shadow-sm` on `<article>` AND render an explicit `Selected` badge next to the title:

```jsx
{isChecked && (
  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-blue-100 text-blue-800 border border-blue-200">
    <span aria-hidden="true">✓</span> Selected
  </span>
)}
```

### 3.6 Active Filter Pills & Summary Strip (`SearchPage.jsx`, `FilterSidebar.jsx`)
Any selection made in a sidebar, URL query, or map view MUST be mirrored in the main content header strip so users always know why results are filtered:
- Prefix the strip with `<span className="text-xs font-semibold text-gray-500 uppercase tracking-wider">Active:</span>`.
- Use domain-coded pill tokens: Search (`blue-100/800/200`), Map Cluster (`emerald-100/900/200`), Tag (`indigo-100/800/200`), Years (`amber-100/800/200`).
- Dismiss buttons inside pills MUST maintain a minimum `24×24px` interactive hit area (`inline-flex items-center justify-center min-w-6 min-h-6 -mr-1 rounded-full hover:bg-black/5 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-current`) and a specific `aria-label="Remove <filter>"`.
- Sidebar sections with selections MUST show a live count (`Tags (N)`) and a local `Clear` / `Reset` action, alongside a single `Clear All` / `Reset all` escape hatch.

### 3.7 Media Thumbnail Strip (`ObjectPage.jsx`, `ReviewPage.jsx`)
Convert thumbnail selectors into explicit `aria-pressed={isSelected}` buttons with a 3-cue active indicator:

```jsx
<button
  key={img.id || idx}
  type="button"
  aria-pressed={isSelected}
  onClick={() => setActiveImageIdx(idx)}
  className={`flex-shrink-0 w-24 rounded-lg border overflow-hidden text-left transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600 ${
    isSelected
      ? 'border-blue-600 ring-2 ring-blue-500/30 bg-blue-50/40 shadow-xs'
      : 'border-gray-200 hover:border-gray-400 bg-white'
  }`}
>
  <img ... className="w-full h-16 object-cover bg-gray-100" />
  <div className={`px-2 py-1 text-[11px] leading-tight border-t ${
    isSelected ? 'bg-blue-50 border-blue-200' : 'bg-white border-gray-100'
  }`}>
    <p className={`truncate ${isSelected ? 'font-bold text-blue-900' : 'font-semibold text-gray-900'}`}>
      {isSelected ? '● ' : ''}{img.db_identifier || `${object.id}.${idx + 1}`}
    </p>
    <p className="text-gray-500 truncate">{img.image_type || 'Image'}</p>
  </div>
</button>
```

### 3.8 Map Markers & Fused Clusters (`MapVisualizer.jsx`, `index.css`)
- Preserve tiered `.map-cluster-badge` sizing (`36px` / `44px` / `52px`) and blues (`#1d4ed8`, `#1e40af`, `#3730a3`) with `border: 3px solid #ffffff` and outer halo `box-shadow`.
- Keep `.leaflet-marker-icon:focus-visible` (`outline: 3px solid #1d4ed8; outline-offset: 3px; border-radius: 9999px;`) so keyboard map navigation highlights the active pin.
- Preserve the cross-page selection handoff: clicking a cluster navigates to `/search?ids=...&map_label=...`, where `FilterSidebar` renders the emerald `Map Selection` card and `SearchPage` renders the emerald `Map Cluster` active pill.

---

## 4. Standard Component Recipes

### 4.1 Page Shell & Container Width Tiers
All pages render inside [Layout.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/Layout.jsx) (`<div className="flex flex-1 min-h-0 overflow-hidden"><Outlet /></div>`):

| Page Type | Outer `<main>` Wrapper | Inner Width Container | Pages |
| :--- | :--- | :--- | :--- |
| **Gallery w/ Sidebar** | `<div className="flex flex-1 min-h-0 overflow-hidden h-full">` + `<aside>` + `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">` | `max-w-7xl mx-auto space-y-6` | [SearchPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/SearchPage.jsx) |
| **Full-Viewport Map** | `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">` | `max-w-7xl mx-auto h-full flex flex-col` | [MapPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/MapPage.jsx) |
| **Editorial / Landing** | `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50">` | `max-w-7xl mx-auto px-4 sm:px-6 lg:px-8` | [LandingPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/LandingPage.jsx) |
| **Admin Discovery** | `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">` | `max-w-6xl mx-auto space-y-6` | [DiscoveryPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/DiscoveryPage.jsx) |
| **Artifact Detail** | `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">` | `max-w-5xl mx-auto` | [ObjectPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/ObjectPage.jsx) |
| **Forms & Review Queue** | `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6">` | `max-w-4xl mx-auto space-y-6 pb-8` | [EditObjectPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/EditObjectPage.jsx), [ReviewPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/ReviewPage.jsx) |
| **Centered Auth Card** | `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50 p-6 flex items-center justify-center">` | `w-full max-w-md` | [LoginPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/LoginPage.jsx) |

### 4.2 Button Hierarchy & Natural Feedback
Every button MUST include `rounded-lg`, tactile press feedback (`active:scale-[0.98] motion-reduce:transform-none transition`), disabled cursor/opacity (`disabled:opacity-50 disabled:cursor-not-allowed`), and a high-contrast `:focus-visible` outline:

| Variant | Canonical Classes | Used For |
| :--- | :--- | :--- |
| **Primary** | `px-4 py-2 text-sm font-semibold text-white bg-blue-600 hover:bg-blue-700 rounded-lg shadow-sm` | Save Artifact, Discover, Login, Clear Filters CTA |
| **Positive / Commit** | `px-4 py-2 text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700 rounded-lg shadow-sm` | Accept (Review Queue), Import Selected (Discovery) |
| **Secondary** | `px-4 py-2 text-sm font-medium text-gray-700 bg-white hover:bg-gray-50 border border-gray-300 rounded-lg shadow-2xs` | Cancel, Back, Previous, Skip, Reset Defaults |
| **Tonal Secondary** | `px-3 py-1.5 text-xs font-medium text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 rounded-lg` | Zoom / Inspect, Add Keyword, All Shortcuts, Retry Image Fetch |
| **Destructive Solid** | `px-4 py-2 text-sm font-semibold text-white bg-red-600 hover:bg-red-700 rounded-lg shadow-sm` | Confirm Delete, Object Delete button |
| **Destructive Tonal** | `px-3 py-1.5 text-xs font-medium text-red-700 bg-red-50 hover:bg-red-100 border border-red-200 rounded-lg` | Deny (Review Queue), Reject (Discovery), Cancel Search |

### 4.3 Form Inputs, Selects, Textareas & Labels
- **Explicit Programmatic Labeling:** Every `<input>`, `<select>`, and `<textarea>` MUST pair `<label htmlFor={id}>` with `id={id}` (use React `useId()` when rendering lists/reusable fields). Never rely on `placeholder` as a label.
- **Canonical Input Class:**
  `w-full px-3 py-2 bg-white border border-gray-300 rounded-lg text-sm text-gray-900 shadow-2xs placeholder:text-gray-400 focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-blue-600`
- **Validation Error State:** Add `aria-invalid="true"` and `aria-describedby={errorId}` alongside `border-red-500 focus-visible:outline-red-600` and a `<p id={errorId} role="alert" className="mt-1 text-xs text-red-600">` hint.
- **IME-Safe Enter Handling:** Guard `Enter`-to-add/submit handlers with `if (e.nativeEvent?.isComposing || e.isComposing || e.keyCode === 229) return;` (as in [DiscoveryPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/DiscoveryPage.jsx)).

### 4.4 Cards & Artifact Media
- Interactive gallery cards ([ArtifactGrid.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ArtifactGrid.jsx)) wrap the entire card in `<Link>` with `rounded-lg shadow-sm border border-gray-200 hover:shadow-md hover:border-gray-300 transition` and `group-hover:text-blue-600` on the `<h3>` title.
- All external or proxied artifact `<img>` tags MUST set `referrerPolicy="no-referrer"`, descriptive `alt`, and an `onError` fallback that clears `e.target.onerror = null` and falls back to `/placeholder-artifact.svg`.

### 4.5 Loading, Empty, Alert & Native `<dialog>` Patterns
- **Loading:** Inline badge (`inline-flex items-center gap-1.5 text-xs font-medium text-blue-700 bg-blue-50 px-2.5 py-1 rounded-full border border-blue-100`) with `<progress className="loading-spinner loading-spinner--xs" />` + `motion-safe:animate-pulse` card skeletons matching the grid layout ([ArtifactGrid.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ArtifactGrid.jsx)).
- **Empty State:** Centered `bg-white rounded-lg border border-gray-200 p-12 text-center space-y-4` with decorative SVG (`aria-hidden="true"`), clear heading, 1-sentence guidance, and primary recovery button.
- **Status vs. Alert Banners:**
  - Polite status (`role="status" aria-live="polite"`): `p-4 rounded-lg bg-emerald-50 border border-emerald-200 text-sm text-emerald-900` with optional `Undo` / `Dismiss` control.
  - Critical error (`role="alert"`): `p-4 rounded-lg bg-red-50 border border-red-200 text-sm text-red-800` with recovery action (`Retry` or `Log in` on `401`).
- **Native `<dialog>` Modals (`INV-UI-02`):** Destructive confirmations MUST use [ConfirmDialog.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ConfirmDialog.jsx) (`Cancel` autofocused, `Esc`/close blocked while `isSubmitting`), never `window.confirm()` or `window.alert()`. Image inspection uses [ImageLightbox.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ImageLightbox.jsx).

---

## 5. Accessibility, Contrast, Motion & Security Guardrails

- **Keyboard Focus Rings (`:focus-visible`):** **NEVER** write bare `focus:outline-none` without a `>= 3:1` visible replacement. Prefer `focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-600` (which stays intact in Windows `forced-colors: active` mode) over `box-shadow`-only rings.
- **Target Size (WCAG 2.5.8):** Ensure interactive buttons, pill dismiss `×` icons, and compact controls maintain at least `24×24 CSS px` (`min-w-6 min-h-6`), or `>= 24px` spacing between centers.
- **Contrast (WCAG 1.4.3 & 1.4.11):** `>= 4.5:1` for normal text, `>= 3:1` for UI boundaries, active selection indicators, and focus outlines. Do not drop below `text-gray-500` on `bg-white`/`bg-gray-50` for functional text.
- **Assistive Technology Hygiene:** Add `aria-hidden="true"` to all decorative `<svg>` icons and visual glyphs (`✓`, `★`, `●`, `○`). Keep `aria-label` concise and aligned with visible text (WCAG 2.5.3).
- **Motion:** Gate all pulse/scale/transition flourishes with `motion-safe:*` or `@media (prefers-reduced-motion: reduce)` (already enforced for `<progress>` in [index.css](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/index.css)).
- **XSS & API Safety:** Per [security-rules.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/rules/security-rules.md) and [api-response-rule.md](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/.agents/rules/api-response-rule.md), never use `innerHTML` or inline `on*` handlers, validate external links to `https://` only, check HTTP `204` before parsing JSON, and display visible error alerts on API failures.

---

## 6. Page-by-Page Alignment Matrix (Aligned With Data Gallery)

| File | Alignment Status & Applied Changes |
| :--- | :--- |
| [Layout.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/Layout.jsx) | **Aligned:** Uses `<NavLink>` (`aria-current="page"`) with §3.1 3-cue active pill (`bg-blue-50 text-blue-700 font-semibold ring-1 ring-inset ring-blue-200`) and `whitespace-nowrap`, two-tier header (`Primary` bar with right-pinned `ml-auto` utilities + conditional `bg-slate-50 border-t` `Admin` sub-bar when `isAdmin`), tonal secondary `mailto:hallie.meredith@wsu.edu` Contact `<a>` button (native `<a>`, no `role="button"`), and standardized `Logout` / `Admin Login` focus rings. |
| [SearchPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/SearchPage.jsx) | **Aligned (Reference Standard):** Wrapped search bar in `<search>`, added `aria-hidden="true"` on decorative SVGs, upgraded `:focus-visible` outlines, standardized sort option to `Material (A–Z)`, and sized pill dismiss `×` buttons to `min-w-6 min-h-6`. |
| [FilterSidebar.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/FilterSidebar.jsx) | **Aligned:** Applied §3.4 `has-[:checked]:bg-blue-50` tag row marking, `rounded-lg` inputs, `aria-label="Filter tags"`, and `✓`/`○` glyph + `aria-pressed` on the `0–899 CE` toggle (§3.2). |
| [ArtifactGrid.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/ArtifactGrid.jsx) | **Aligned (Reference Standard):** Removed obsolete `aspect-w-3 aspect-h-2` class, standardized card metadata label to `Material:`, added card `hover:border-gray-300` + `:focus-visible` link outline, and styled `role="alert"` / empty cards. |
| [LandingPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/LandingPage.jsx) | **Aligned:** Wrapped in `<main className="flex-1 min-h-0 overflow-y-auto bg-gray-50">`, upgraded hero CTAs to `rounded-lg` §4.2 tokens, rendered features and Creators (`<ul role="list">`) as `bg-white border border-gray-200 rounded-lg p-6 shadow-sm` cards, and added semantic `<footer>` inquiry strip with tonal `mailto:hallie.meredith@wsu.edu` Contact `<a>` button matching the header link's accessible name. |
| [MapPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/MapPage.jsx) & [MapVisualizer.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/components/MapVisualizer.jsx) | **Aligned:** Standardized `<h1>` to `text-2xl font-bold text-gray-900`, added `<progress className="loading-spinner" />` + `role="alert"` error card, and aligned map frame to `border-gray-200 shadow-sm`. |
| [ObjectPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/ObjectPage.jsx) | **Aligned:** Standardized header buttons to §4.2 `rounded-lg`, added §3.7 `aria-pressed` + `●` badge on selected thumbnails, aligned provenance card to `bg-slate-50 border-slate-200`, and added `<progress className="loading-spinner" />` + `role="alert"`. |
| [EditObjectPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/EditObjectPage.jsx) | **Aligned:** Wrapped in `<main>` (`max-w-4xl`), standardized `<h1>` to `text-2xl`, bound `htmlFor`/`id` on every control, applied §4.3 `rounded-lg` inputs + §4.2 buttons, and upgraded error banner to `role="alert"`. |
| [DiscoveryPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/DiscoveryPage.jsx) | **Aligned:** Replaced purple `Review Queue` button & badges, removed `opacity-85` on unselected cards, added `✓ Selected` badge + §3.5 3-cue card marking, sorted discovery keywords alphabetically, upgraded Depiction Strictness to a native `.discovery-range-slider` (`0–100`), standardized `Museums`, `Material:`, and `previously rejected` labels, grouped confidence filters (§3.3), and added `✓`/`○` + `aria-pressed` on era/preset buttons (§3.2). |
| [ReviewPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/ReviewPage.jsx) | **Aligned:** Standardized `<h1>` to `text-2xl`, switched Accept CTA to `bg-emerald-600 hover:bg-emerald-700`, bound `htmlFor`/`id` + §4.3 inputs, added `<progress className="loading-spinner" />`, and unified card radii to `rounded-lg border-gray-200` (preserving `INV-UI-03` block scroll). |
| [LoginPage.jsx](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/pages/LoginPage.jsx) | **Aligned:** Wrapped in `<main>`, promoted heading to `<h1>` (`text-2xl`), bound `htmlFor`/`id` + `autoComplete`, upgraded inputs/button to `rounded-lg`, and added `role="alert"`. |
| `App.css` *(Removed)* | **Cleaned Up:** Deleted unused Vite starter CSS (`App.css`); all global base rules (`accent-color: #2563eb`, `color-scheme: light`, `forced-colors` `[aria-current="page"]` / `[aria-pressed="true"]`) live in [index.css](file:///Users/asafkedar/Documents/WSU/year%204/Semester%202/CPT_S-421/Cpts421Project/code/frontend/src/index.css). |

---

## 7. Pre-PR UI Polish & Selection Checklist

Before concluding any frontend change, verify:
1. **3-Cue Selection:** Does every active nav link, toggle, segmented control, checkbox/radio row, and selectable card show **surface tint + border/ring contrast (`>= 3:1`) + glyph/weight**, paired with `aria-current`, `aria-pressed`, or `:checked`?
2. **No Dimmed Cards:** Are all unselected candidate/gallery cards rendered at `100%` opacity (`opacity-100`)?
3. **Data Gallery Surfaces:** Do cards use `bg-white border border-gray-200 rounded-lg shadow-sm` over `bg-gray-50` `<main>`?
4. **Scroll Safety (`INV-UI-03`):** Are scrollable `<main>` wrappers block containers (`flex-1 min-h-0 overflow-y-auto`), never `flex-col` directly wrapping `overflow-hidden` cards?
5. **Single-Purpose Hues:** Are `purple-*`, `green-*`, and ad-hoc link colors avoided in favor of the §2.2 palette?
6. **Radii & Controls:** Do all standard buttons, inputs, selects, textareas, and alerts use `rounded-lg` (modals `rounded-xl`, pills `rounded-full`)?
7. **Programmatic Labels & Numeric `0` (`INV-UI-01`):** Does every form control have a `<label htmlFor={id}>`, and do year/coord fields preserve `0`?
8. **Keyboard Focus & Target Size:** Is `:focus-visible` clearly visible (`outline-2`, `>= 3:1` contrast, never bare `focus:outline-none`), and are pill close buttons/icons `>= 24×24px`?
9. **Accessible States & Media:** Are loading states using `<progress className="loading-spinner">`, errors using `role="alert"`, statuses using `role="status"`, decorative SVGs using `aria-hidden="true"`, and images setting `referrerPolicy="no-referrer"` + `/placeholder-artifact.svg` fallback?
10. **Motion & Security:** Are animations guarded by `motion-safe:*` / `prefers-reduced-motion`, and are `innerHTML`, `window.confirm()`, and inline `on*` handlers completely absent?
