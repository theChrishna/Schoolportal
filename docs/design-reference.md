# Design reference: layout and design language (draft for review)

Status: **approved on 24-11-2026, with the owner's decisions in section 8.** Nothing is built yet; the layout is built in steps after a separate plan is approved. Where the sections below still show a choice, section 8 decides it.

We borrow the **layout pattern and the thinking** of the Cloudflare dashboard. We do **not** use its colours, logo, name, icons, illustrations or text. The palette, icon set and words below are our own.

Everything here is adjusted for our users: older office staff who are not comfortable with software (see `docs/ui-guidelines.md`, which stays the rulebook; this file only adds a layout and a design language on top of it).

## 1. Sources and what each gave us

| Source | What we took | Notes |
|---|---|---|
| **Kumo**, Cloudflare's open-source component library ([github.com/cloudflare/kumo](https://github.com/cloudflare/kumo), read at commit `36a96e5`, 20-11-2026) | How the tokens are structured (surfaces, text, lines, focus, status); sizes of controls, cards, tables and dialogs; sidebar behaviour; dark mode approach | **Licence: MIT** (Copyright 2026 Cloudflare, Inc.). Used **only as a reference**: no code, class names, icons or branding copied. Its own icons come from Phosphor (a separate MIT set). |
| Blog: [Redesigning CloudFlare](https://blog.cloudflare.com/redesigning-cloudflare/) (1 May 2015) | "Modules": each setting is a block with a name, a short description, the control on the right, and help that opens in place instead of on another page. One visual framework so new features look the same. Plain CSS controls, no image-heavy buttons. | Old (2015) and before today's sidebar layout, but the module idea is still how the dashboard works. |
| Changelog: [Unified dashboard navigation](https://developers.cloudflare.com/changelog/post/2026-10-12-unified-dashboard-navigation/) (12 Oct 2026) | One main navigation for everything; sections named by **what you do** ("Networking", "Traffic controls"), not by product names. | The address you gave (`/changelog/new-cloudflare-one-navigation-and-product-experience/`) returns "Page not found" today; this is the closest entry. |
| Changelog: [Network Services navigation update](https://developers.cloudflare.com/changelog/post/2026-01-15-networking-navigation-update/) (15 Jan 2026) | An **Overview page with the most common tasks**; product names removed from the top level; items grouped as tasks ("Routes", "Connectors", "Insights"). | |
| Blog: [New Zero Trust navigation](https://blog.cloudflare.com/zero-trust-navigation/) (7 Mar 2023) | Three principles: **consistency, interconnectivity, discoverability**. Account switcher at the top of the sidebar. **One table design everywhere.** | |
| Screenshots in `docs/design-reference/` | — | The folder did not exist, so there were no screenshots. |
| Live measurement in the built-in browser | — | The browser was **not signed in** to Cloudflare (it showed the sign-in page), so nothing was measured live. Numbers below come from Kumo's source. "Not measured" is written where a number is a guess. |

## 2. The layout

```
┌──────────────────────────────────────────────────────────────────────┐
│ Full access mode · banner (platform admin only)                      │
├──────────────┬───────────────────────────────────────────────────────┤
│ SIDEBAR      │ TOP BAR: You are working in: Demo College of Arts     │
│              │          [Change institute]      email · हिंदी · Sign out│
│ Institute    ├───────────────────────────────────────────────────────┤
│ switcher     │ ← Students                         (back link)        │
│              │ PAGE TITLE                          [Main action]     │
│ Home         │ One line saying what this page is for.                │
│ Collect fees │ ───────────────────────────────────────────────────── │
│ Students     │ [ Search box ………………………… ] [Search]                  │
│ Fees         │ Filters: Status ▾  Class ▾  Section ▾   Clear         │
│ Staff        │ 45 students found                    [Print this list]│
│ Scholarships │ ┌───────────────────────────────────────────────────┐ │
│ Exams        │ │ Table                                             │ │
│ Dashboard    │ └───────────────────────────────────────────────────┘ │
│ ──────────── │                                                       │
│ Data tools   │                                                       │
└──────────────┴───────────────────────────────────────────────────────┘
```

### 2.1 Sidebar (main navigation)

**In the reference (Kumo):** a left rail **260 px** wide (16.25rem), which can shrink to a **57 px icon-only rail**. Below **768 px** wide it becomes a sheet that slides in. Opening and closing animate in 250 ms. The account switcher sits at the top. Sections are named by task, not by product.

**For us:**
- About **300 px** wide (16.5rem at our 18 px text), so labels in Hindi fit. A label that is too long wraps to a second line; it is never cut short.
- **Never icon-only.** Every item is an icon *and* its words. There is no collapse button: older staff lose items that turn into bare icons.
- At the top: **"You are working in: [institute]"** with **Change institute**, if the person has more than one institute.
- Item order follows daily work, not modules: Home, Collect fees, Students, Fees, Staff, Scholarships, Exams, Dashboard. A thin line, then the tools used by one person: Data tools. People only see the items their role allows, as today.
- The current page: a tinted background (accent tint), the label in the accent colour and bold, and `aria-current="page"`. **No coloured bar on the left edge.**
- Below **1100 px** wide (our existing breakpoint), the sidebar is replaced by a **Menu** button in the top bar that opens the same list as a panel. It opens with a click, never on hover, and closes with a click or the Escape key. No animation beyond a short fade.
- **Print:** the sidebar, top bar and banner are hidden (as the header is today).

### 2.2 Top bar

**In the reference:** a slim bar across the content area with account and help links. Height **not measured** (about 48–56 px in Kumo-based pages).

**For us:** about **64 px** (3.5rem), so every link in it can be a 44 px target. It holds:
- left: the institute name (and **Menu** below 1100 px);
- right: the person's email, **Change my password**, **हिंदी / English**, **Sign out**.

The full-access banner stays above everything, full width.

### 2.3 Page title area

**In the reference (Kumo "page header"):** a breadcrumb row with a line under it; then the title (about **30 px**, semibold) with a one-line description under it (about 65 characters wide, quieter colour); then a row of actions on the right, with a line under it.

**For us:**
- A **back link** in words ("← Students") instead of a breadcrumb trail. Breadcrumbs only on pages three levels deep.
- **Title** 1.75rem (31.5 px), bold. **One line** under it in plain words that says what the page is for.
- **One main action** on the right (blue button), others as quieter buttons. On narrow screens they move under the title.
- No line under the actions; spacing alone separates the title area from the content.

### 2.4 Cards ("modules")

**In the reference:** a white card, **8 px** corners, a 1 px outline (black at 10%), a very small shadow, **16 px** padding. A "layered" card has a header strip (a slightly grey background) above a white body. Each module has a name, a short description, controls on the right, and help that opens inside the card.

**For us:**
- White, **10 px** corners (as today), 1 px `--line` outline, **no shadow** (prints cleanly).
- **24–27 px** padding (1.5rem): our 18 px text needs more room than their 14 px.
- Module pattern for settings pages (Data tools, Fee structure, Rules for agreed fees): **name** (bold), **one sentence** saying what it does, the **control or button on the right**, and a **"How does this work?"** link that opens the help inside the card (`<details>`, as `.help-list` does today).
- **Never a card inside a card.**

### 2.5 Tables

**In the reference:** **12 px** cell padding, a semibold header row with a line under it, a white header background, and optional sticky first or last columns with a soft fade when the table scrolls sideways. One table design across every product.

**For us:**
- Keep today's table: about **14 × 16 px** cell padding, bold header on a light grey band (`--surface-muted`), a line between rows, the whole table in a framed box that scrolls sideways inside itself.
- Add: **sticky first column** (the name) on wide tables, so the row label stays visible while scrolling.
- Money: right-aligned, same-width digits (`tabular-nums`), never wrapped.
- Row actions: words ("Open", "Collect"), at least 44 px tall.
- Every list prints: the frame, grey band and buttons disappear on paper (as today).

### 2.6 Forms

**In the reference:** controls **36 px** tall (40 px large), 8 px corners, a 1 px outline at about 10% black (about 1.2:1 contrast, which is too faint for us), and a 1.5–2 px focus ring.

**For us:**
- Labels **above** each box, bold, never only a placeholder.
- Boxes **44 px** tall at least, 8 px corners, **2 px edge in `--field-border` (3.4:1 or more)**.
- Focus: a **3 px ring in the accent colour**, 2 px away from the box, on *every* control (fields, buttons, links, tabs, tiles).
- Errors: in words under the box, in the danger colour, with the box edge in danger colour.
- Long forms in sections with a heading. "Save and add next" stays where people enter many records.

### 2.7 Dialogs

**In the reference:** a centred panel **512 px** wide (768 px large), 12 px corners, a soft shadow, opens 4 rem from the top, fades and grows in about 150 ms.

**For us:** **no pop-up dialogs for decisions.** Risky actions keep their own "Is this right?" page (`templates/confirm.html`), as the guidelines require. A dialog is only allowed for choosing from a list (for example a student picker), never for confirming money or removing access.

### 2.8 Empty states

**In the reference:** a centred block: a small picture, a title, one or two lines of text (balanced, about 35rem wide), and a button.

**For us:** no picture. A heading that says what is missing ("No students in this class yet"), one sentence on what to do, and **the button that does it** ("Add a student", "Add many students from a file"). When the empty list comes from a search: "No student matches "Rahul". Check the spelling, or clear the search."

### 2.9 Messages

**In the reference:** a banner across the page in a status tint (info or warning), and short toasts that disappear.

**For us:**
- Messages at the top of the page in a status tint, **with a word first** ("Saved.", "Problem:"), and they **stay** until the next page. **No toasts** that vanish before an older person has read them.
- Problems in a form are listed at the top **and** next to each box.
- Each status colour always comes with a word (see the status table in 4.3).

## 3. Design language in words and numbers

| Topic | Reference (Kumo) | Ours |
|---|---|---|
| Feeling | Calm, flat, grey-on-white, one strong accent, very little decoration | The same calm, but bigger and plainer: large text, plain words, one main action per screen |
| Base text | 14 px; 12 and 13 px for small text; 16 px large | **18 px** body; nothing under **18 px** (section 9) |
| Text sizes | 12 / 13 / 14 / 16; page title 30 | **18 / 20 / 24 / 32 / 36** (section 9) |
| Line height | 1.5 | 1.55 body, 1.3 tight, 1.2 title; Hindi taller (section 9) |
| Spacing | 4 px steps (Tailwind) | 0.25rem steps of our 18 px: **4.5 / 9 / 13.5 / 18 / 27 / 36 / 54 px** |
| Corners | 2 / 6 / 8 / 12 px | **6** (status pills) / **8** (fields, buttons) / **10** (cards, tables) |
| Lines | 1 px at 10% black | 1 px `--line` for decoration; **2 px `--field-border`** on controls |
| Shadows | Very small on cards, soft on dialogs | None on cards; only the suggestion list keeps its soft shadow |
| Controls | 36 px tall | **44 px** at least (`--target`) |
| Focus | 2 px ring | **3 px ring, 2 px gap**, accent colour, on every control |
| Motion | 100 ms colour changes; 250 ms sidebar | 100–150 ms colour changes only; nothing slides; respects "reduce motion" |
| Icons | Phosphor, thin outline, often alone in buttons | **Lucide**, thin outline, **always with words** (section 5) |
| Dark mode | Every colour has a light and a dark value (`light-dark()`); switched by a page attribute | **Built 25-11-2026**, each person's choice, Light by default. Same token names, one dark list switched by `data-theme` (not `light-dark()`, which older office browsers lack). See "Dark mode" below. |
| Page width | Full width beside the sidebar | **80%** rule kept (open question 1) |

## 4. Colours: our palette with the same structure

### 4.1 The structure we copy (not the values)

Kumo splits colour into roles. We use the same roles with our own values:

| Role | What it is for | Kumo name (for reference only) | Our token |
|---|---|---|---|
| Canvas | Page background | canvas | `--bg` |
| Surface | Cards, tables, top bar, sidebar | base | `--surface` |
| Recessed surface | Table header band, code, holiday cells | recessed / tint | `--surface-muted` *(new)* |
| Text | Normal text | default | `--text` |
| Quiet text | Help, labels in lists | subtle | `--muted` |
| Placeholder | Example text inside an empty box | placeholder | `--placeholder` *(new)* |
| Line | Card and table outlines, lines between rows | line / hairline | `--border` |
| Field edge | Edges of boxes and small buttons | (control ring) | `--field-border` *(on branch `fix-field-border-contrast`)* |
| Accent | Main buttons, links, selected item | brand | `--accent` |
| Accent hover | Hover on main buttons and links | brand-hover | `--accent-hover` |
| Accent tint | Background of the selected sidebar item | (tint) | `--accent-tint` *(new)* |
| Focus | The focus ring | focus | `--focus` *(new; same as the accent)* |
| Status × 4 | success, warning, danger, info: a tint background, a strong text colour, an edge | `*-tint` + `*` | `--ok-*`, `--warn-*`, `--danger-*`, `--info-*` |

We do **not** use Cloudflare's brand orange (or any orange as the accent), and no value is copied from Kumo.

### 4.2 Accent options (pick one)

Preview: [design-reference/accent-options.svg](design-reference/accent-options.svg) (selected sidebar item, a field, a field with the focus ring, a main button, a quieter button, a link, and the status colours).

| Option | Accent | Hover | Tint | White on accent | Accent text on white / page / tint | Focus ring vs white / page | Notes |
|---|---|---|---|---|---|---|---|
| **A · Ink blue** | `#1a56b0` | `#123f82` | `#e7eefa` | 7.00 | 7.00 / 6.41 / 6.00 | 7.00 / 6.41 | **Today's colour.** No change for staff. Same hue as the "info" status (as in Kumo); the word next to it tells them apart. |
| **B · Peacock teal** | `#0b6b6f` | `#07504f` | `#e1f1f0` | 6.27 | 6.27 / 5.75 / 5.39 | 6.27 / 5.75 | Warmer, more our own. Close in hue to the "success" green, so success keeps its word and its own green. |
| **C · Aubergine** | `#5b3592` | `#45267a` | `#efe8f7` | 8.86 | 8.86 / 8.13 / 7.41 | 8.86 / 8.13 | The most distinct: different from every status colour. Strongest contrast. Least like a "standard" web link. |

All pass: text 4.5:1 or better (all are 5.4:1 or better), focus rings 3:1 or better.

### 4.3 Neutrals and status colours (the same for every option)

| Token | Value | On white | On page `#f4f5f7` | On `--surface-muted` | Need |
|---|---|---|---|---|---|
| `--text` | `#15191f` | 17.64 | 16.17 | 15.57 | 4.5 |
| `--muted` | `#3f4753` | 9.39 | 8.60 | 8.28 | 4.5 |
| `--placeholder` | `#5c6573` | 5.89 | 5.40 | 5.20 | 4.5 |
| `--field-border` | `#7b8592` | 3.74 | 3.43 | 3.30 | 3.0 |
| `--border` | `#c9d0d9` | 1.55 | 1.43 | 1.37 | decoration only (never the only sign of a control) |

| Status | Word examples | Text | Tint | Edge | Text on tint | Text on white | Edge vs white |
|---|---|---|---|---|---|---|---|
| Success | Paid, Verified, Studying | `#14532d` | `#e6f4ea` | `#4d9a6a` | 8.02 | 9.11 | 3.42 |
| Warning | Waiting for approval, Left | `#7a3e00` | `#fff3e0` | `#c27a1a` | 7.61 | 8.34 | 3.45 |
| Danger | Refused, Bounced, Problem | `#9b1c1c` | `#fdecec` | `#d05454` | 7.14 | 8.15 | 4.14 |
| Info | Note, Under review | `#173f80` | `#e8effb` | `#5b82c7` | 8.82 | 10.20 | 3.84 |
| Neutral | Cancelled, Entered in error | `#15191f` | `#eef1f5` | `#c9d0d9` | 15.57 | — | (decoration) |

Rules: **a status is always a word**; colour only helps. The edge colour is used when a status marks a control (for example a box with a problem), so it meets 3:1. These text and tint values are today's values; only the edges and the info set are new as tokens.

## 5. Icons

### 5.1 The set

| | Lucide (proposed) | Tabler (alternative) | Phosphor (what Kumo uses) |
|---|---|---|---|
| Style | Thin outline, 24 px grid, 2 px stroke, rounded | Thin outline, 24 px grid, 2 px stroke | Thin outline (several weights) |
| Size | about 2,100 icons (release 1.79.0) | about 5,900 | about 1,500 |
| Licence | **ISC**, plus **MIT** for the icons it took from the Feather set; both short and permissive (keep both notices) | **MIT** | **MIT** |
| Indian rupee, school, ID card | Yes (`indian-rupee`, `receipt-indian-rupee`, `school`, `id-card`) | Yes | Yes |

**Proposed: Lucide.** Clean, readable thin outlines, close to the reference's style, without using the same set as Cloudflare's library. (Phosphor would look the most like the reference, which is the reason not to pick it.)

### 5.2 How it would be added (no outside CDN)

1. Download one **pinned** Lucide release that has been out for at least two weeks (1.79.0 came out today, 24-11-2026, so we would take an earlier 1.7x release), check its checksum against the published package, and put **only the icons we use** in `static/vendor/lucide-<version>/` with its `LICENSE` file. The same approach as HTMX.
2. Join them into one `sprite.svg` (one file, one download, cached).
3. A template tag `{% icon "users" %}` writes `<svg class="icon" aria-hidden="true" focusable="false"><use href="…/sprite.svg#users"/></svg>`. The **words always come next to it**, so the icon is hidden from screen readers.
4. Icons are 20 px (about 1.1× the text), use the text colour (`currentColor`), and print in black.
5. To update: a new folder with the new version, and change one path (as for HTMX).

### 5.3 Proposed icons

All names checked in Lucide 1.79.0.

| Where | Words (never removed) | Lucide icon |
|---|---|---|
| Sidebar | Home | `house` |
| Sidebar | Collect fees | `hand-coins` |
| Sidebar | Students | `graduation-cap` |
| Sidebar | Fees | `indian-rupee` |
| Sidebar | Staff | `users` |
| Sidebar (staff pages) | Attendance / Leave | `calendar-check` / `calendar-x` |
| Sidebar | Scholarships | `award` |
| Sidebar | Exams | `clipboard-list` |
| Sidebar | Dashboard | `layout-dashboard` |
| Sidebar | All institutes | `building` |
| Sidebar | Data tools | `wrench` |
| Data tools | Who can use the portal | `shield-user` |
| Top bar | Change institute | `arrow-left-right` |
| Top bar | Change my password | `key-round` |
| Top bar | हिंदी / English | `languages` |
| Top bar | Sign out | `log-out` |
| Action | Add a student / Add … | `plus` |
| Action | Search | `search` |
| Action | Print this list | `printer` |
| Action | Download (Excel) | `download` |
| Action | Upload documents | `upload` |
| Action | Change details | `pencil` |
| Action | Approve / Refuse | `check` / `x` |
| Action | Back | `arrow-left` |
| Action | Remove access | `user-minus` |
| Action | Open the document | `file-text` |
| Action | Receipt | `receipt-indian-rupee` |
| Action | Refund | `undo-2` |
| Action | Hand over cash / Pay into the bank | `banknote` / `landmark` |
| Message | Saved / Problem / Check this / Note / Waiting | `circle-check` / `circle-x` / `triangle-exclamation-point` / `info` / `clock` |

## 6. What we keep and what we change for our staff

| Reference habit | Our rule |
|---|---|
| 14 px text, 12–13 px small text | **18 px** text, nothing under **16 px** |
| Icon-only buttons and a collapsible icon rail | **Words beside every icon**; the sidebar never shrinks to icons |
| Faint 1 px field outlines (about 1.2:1) | **2 px field edges at 3:1 or more** (`--field-border`) |
| 1.5–2 px focus ring | **3 px focus ring, 2 px gap**, on every control |
| Product names in the navigation | **Plain task words** ("Collect fees", "Who can use the portal"), translatable |
| Full-width content beside the sidebar | **80% page width** (open question 1) |
| Toasts that disappear | Messages that **stay** until the next page |
| Pop-up dialogs to confirm | **Own confirmation page** in plain words |
| Sliding sidebar and animations | No sliding; short colour changes only |
| Screen-only pages | **Print view on every list**; sidebar, top bar and banner hidden on paper |
| Live filtering | Kept: **live search and live filters** as today (HTMX), with the Search button still there |
| English only | **Hindi-ready**: every word translatable, sidebar wide enough for Hindi, Noto Sans Devanagari already self-hosted |
| Dark mode | Each person's choice (Appearance in the profile menu): Light (default), Dark, Match my computer |

## 7. How the tokens map to `static/css/site.css`

Today's `:root` (left) → proposed (right). Names stay the same where they exist, so nothing else in the stylesheet has to change at once; new tokens replace the hard-coded colours found in the audit (`.impeccable/audit/`).

```css
:root {
  /* Surfaces */
  --bg: #f4f5f7;               /* canvas (unchanged) */
  --surface: #ffffff;          /* cards, tables, sidebar, top bar (unchanged) */
  --surface-muted: #eef1f5;    /* NEW: replaces 7 hard-coded #eef1f5 (table header band, badge, code, holidays) */

  /* Text */
  --text: #15191f;             /* unchanged */
  --muted: #3f4753;            /* unchanged */
  --placeholder: #5c6573;      /* NEW: ::placeholder colour (5.4:1 or more) */

  /* Lines and edges */
  --border: #c9d0d9;           /* decoration only: card and table outlines, row lines (unchanged) */
  --field-border: #7b8592;     /* edges of controls, 3:1 or more (already on branch fix-field-border-contrast) */

  /* Accent: option B, Peacock teal (decided 24-11-2026) */
  --accent: #0b6b6f;           /* was #1a56b0 */
  --accent-hover: #07504f;     /* was #123f82 */
  --accent-tint: #e1f1f0;      /* NEW: selected sidebar item */
  --focus: var(--accent);      /* NEW: the focus ring */
  --focus-width: 3px;          /* NEW */

  /* Status: text / tint / edge (text and tint unchanged; edges and info are new tokens) */
  --ok-text: #14532d;     --ok-bg: #e6f4ea;     --ok-edge: #4d9a6a;      /* replaces 4 × #a7d3b5 */
  --warn-text: #7a3e00;   --warn-bg: #fff3e0;   --warn-edge: #c27a1a;    /* replaces 3 × #f0c98f */
  --danger-text: #9b1c1c; --danger-bg: #fdecec; --danger-edge: #d05454;  /* replaces 2 × #efb4b4 */
  --info-text: #173f80;   --info-bg: #e8effb;   --info-edge: #5b82c7;    /* NEW: replaces 4 × #173f80, 4 × #e8effb, 3 × #b7c9ec */

  /* Text sizes (html stays 18px) */
  --text-small: 0.889rem;      /* 16 px: help, status pills, table notes */
  --text-body: 1rem;           /* 18 px */
  --text-large: 1.111rem;      /* 20 px: important lines */
  --text-heading: 1.3rem;      /* 23.4 px: h2 (as today) */
  --text-title: 1.75rem;       /* 31.5 px: h1 (as today) */

  /* Spacing (0.25rem steps of 18 px) */
  --space-1: 0.25rem; --space-2: 0.5rem; --space-3: 0.75rem;
  --space-4: 1rem;    --space-5: 1.5rem; --space-6: 2rem; --space-7: 3rem;

  /* Corners */
  --radius-pill: 6px; --radius: 8px; --radius-card: 10px;

  /* Sizes and layout */
  --target: 2.75rem;           /* 44 px: anything clickable (unchanged) */
  --sidebar-width: 16.5rem;    /* NEW: about 300 px */
  --topbar-height: 3.5rem;     /* NEW: about 64 px */
  --content-max: 100rem;       /* NEW: about 1800 px; replaces the 80% --page-width (decided 24-11-2026) */
  --text-width: 62rem;         /* unchanged */
  --form-width: 40rem;         /* unchanged */
}
/* Below 1100px the sidebar becomes a Menu button (decided 24-11-2026). */
/* One focus ring for every control (replaces the field-only rule) */
:focus-visible { outline: var(--focus-width) solid var(--focus); outline-offset: 2px; }
```

The status rule families (`.status-*`, `.app-*`, `.cond-*`, `.doc-*`, `.message-*`) would then use these tokens instead of their own copies of the same colours.

## 9. Typography (approved 24-11-2026, built on branch `new-typography`)

### 9.1 What the reference uses
Kumo (MIT) ships no font of its own: its components use a `font-heading` class that each product defines, and its documentation site sets **Inter** for everything, with letter-spacing −0.01em, line height 1.5 and Inter's open 4, 6 and 9 (`cv02`–`cv04`). Sizes: 12 / 13 / 14 (body) / 16 px, page title 30 px semibold and slightly tight; labels and buttons medium (500), headings and table headers semibold (600); `tabular-nums` for counts. The live dashboard could not be measured (not signed in), so a different heading font there cannot be ruled out.

### 9.2 Our fonts
| | Font | Licence | Why |
|---|---|---|---|
| English, numbers, ₹ | **Inter 4.1** | SIL OFL 1.1 (free in a product, self-hosting and subsetting allowed, no reserved name) | The reference's own font; large lowercase for easy reading; real ₹ and minus sign; equal-width digits; open 4/6/9 and a tailed l (`cv05`) so l, I and 1 never look alike in admission numbers |
| Hindi | **Noto Sans Devanagari 2.007** | SIL OFL 1.1 | Complete Hindi with all joined letters; drawn to sit with Latin; scaled to 102% so it keeps Noto's own Latin/Hindi size relation next to Inter (Inter's lowercase is 1.9% taller than Noto's Latin) |

Files, sources, checksums and the build command: `static/fonts/README.md`. 117 KB in two variable WOFF2 files (weights 400–700), was 197 KB in six. `font-display: swap` with a size-matched Arial stand-in; Inter preloaded, Hindi loaded only when Hindi is shown.

### 9.3 Scale: the reference's 14 px body is our 18 px
| Role | Reference | Ours | Weight | Line height | Letter-spacing |
|---|---|---|---|---|---|
| Page title | 30 px, semibold, tight | **36 px** (2.0× body; the reference is 2.14×, a little less for long Indian names) | 600 | 1.2 (Hindi 1.4) | −0.02em (Hindi 0) |
| Section title | 16–24 px | **24 px** | 600 | 1.3 (Hindi 1.5) | −0.01em (Hindi 0) |
| Sub-heading | 16 px | **20 px** | 600 | 1.3 | |
| Body | 14 px | **18 px** | 400 | 1.55 (Hindi 1.65) | −0.01em (Hindi 0) |
| Labels, menu items | 14 px medium | **18 px** | 500 | 1.3 (Hindi 1.5) | |
| Buttons, table headers | 14 px semibold | **18 px** | 600 | | |
| Help, status, badges | 12–13 px | **18 px**, quieter colour | 400–600 | | |
| Big figures | | **32 px** | 700 | | equal-width digits |
| Code, short codes | system monospace | **18 px** system monospace | 400 | | 0 |

### 9.4 Money and numbers
Equal-width digits in every table and figure; money columns right-aligned, header included (`th.money`, `td.money`); `|inr` shows ₹ with Indian grouping and the real minus sign (−₹500.00) on screen only; exports and calculations keep plain numbers with the ordinary hyphen-minus.

## 8. Decisions (24-11-2026)

1. **Page width:** the 80% rule is **dropped**. The sidebar sits on the left edge and the content fills the rest of the screen, up to a **maximum content width** on very large screens. Forms keep their narrower width (`--form-width`). (Replaces "80% page width" in sections 3 and 6.)
2. **Accent: option B, Peacock teal** `#0b6b6f` (hover `#07504f`, tint `#e1f1f0`), because option A would look the same as the info-message blue. Section 7 shows these values.
3. **Sidebar order by daily use:** Home, Collect fees, New admission, Students, Fees due, Documents, then Scholarships, Staff and leave, Money and reports, Setup. Each role sees only what it can use. (Replaces the order in 2.1.)
4. **Narrow screens:** a **Menu** button, as in 2.1.
5. **Icons in the sidebar:** yes, Lucide, **always with the word**. Changed 24-11-2026 by the owner's choice: each person may switch on a **narrow menu** (icons only, opens over the page on hover, Tab or a click; off by default; words kept for screen readers). See `docs/ui-guidelines.md` "Page frame and width". The choice is made in the profile menu (top right).
6. **Dark mode:** first "not now"; built on 25-11-2026 at the owner's request as each person's choice, Light by default (see "Dark mode").
7. **Module cards:** yes, starting with Setup and the fee and leave setup pages (recommended; in `docs/TODO.md`).
8. **Messages stay** until the next page (recommended; in `docs/TODO.md`).
9. **References:** the entries in section 1 are used; screenshots may be added later (recommended; in `docs/TODO.md`).
10. **The field-border fix** is merged into main (done 24-11-2026).

## Open questions as first asked (kept for the record)

1. **The 80% page width with a sidebar.** (a) The whole frame (sidebar + content) is 80% of the screen, centred, with grey on both sides; or (b) the sidebar stays at the left edge and only the content area is limited (to 80% of what is left, or to a fixed maximum). (a) keeps today's rule; (b) is how the reference works.
2. **Accent colour:** A (ink blue, today's), B (peacock teal) or C (aubergine)?
3. **Sidebar order and names.** Is "Home, Collect fees, Students, Fees, Staff, Scholarships, Exams, Dashboard, then Data tools" right? Should **Collect fees** be first for counter staff?
4. **The narrow-screen menu.** Below 1100 px, is a **Menu** button acceptable, or should the sidebar items stay visible as a wrapped row (as today)?
5. **Icons:** Lucide, or one of the others? And should the **sidebar** have icons at all, or only the action buttons?
6. **Dark mode:** not now? (The tokens are named so it can be added later.)
7. **"Module" cards on setup pages** (name, one sentence, control on the right, help inside): use them on Data tools and the setup pages first?
8. **Messages that stay** until the next page instead of disappearing toasts: agreed?
9. **The changelog link** you gave is not found today; is "Unified dashboard navigation" (12-10-2026) the one you meant, or is there another page or screenshots you want me to use? Screenshots can go in `docs/design-reference/`.
10. **The field-border fix** is on branch `fix-field-border-contrast` and not in main yet. Merge it first, so this reference and the code agree?

## Dark mode (built 25-11-2026)
Each person chooses **Appearance** in the profile menu (also on My account): **Light** (the default for everyone, so nobody's screen changes by surprise), **Dark**, or **Match my computer**. Saved on the user (`User.theme`, `apps/accounts/appearance.py`), like the language.

- **Style:** Cloudflare's dark style (Kumo's dark neutrals) with our peacock teal. A near-black page (`#030303`), cards only a little lighter (`#0f0f0f`), header bands `#262626`; because cards and page are so close, **thin grey lines (`#333333`) carry the structure**. Soft white text (`#f5f5f5`), quieter text `#b7b7b7`. Status words are pale text on deep tints (green, orange, red, blue). If the page feels too flat on a real monitor, lifting `--bg` to about `#0b0b0b` is one line.
- **Accent:** links, the selected menu item and the focus ring use a pale teal (`#4cc4c7`); filled buttons keep a deeper teal (`#0f7f84`) with white text (`--button`, `--button-hover`, `--button-danger`, new settings so light and dark can differ).
- **How:** the same colour names as light, with a second list under `:root[data-theme="dark"]` in `static/css/site.css`, **on screen only**. Not `light-dark()`: offices still have browsers without it (Chrome 109 on Windows 7), where it would break the colours; with the attribute those browsers simply show light. `color-scheme` follows, so dropdowns, tick boxes and scrollbars turn dark too.
- **Match my computer:** `static/js/theme.js` (in the page head, before the page is drawn) sets light or dark like the computer and follows a change; without scripts it is light.
- **Paper is always light:** printing ignores the dark list, and the receipt and the fee statement keep the light colours on screen too (`.paper`).
- **Contrast** is tested for both lists (`apps/core/tests/test_design_tokens.py`): text 4.5:1, field edges and the focus ring 3:1, and every colour must have a dark value.
