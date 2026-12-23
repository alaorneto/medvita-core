---
name: Medvita
description: Three-layer design system: Skeleton base (fixed neutrals, five fixed state tones, categorical palette, IBM Plex Sans in sentence case, components and shell), Medvita theme (12 colour tokens: brand blue for action and identity teal for avatars/tiles/secondary series, logo and name), and Medvita product extension (subject-grouped rail and clinical domain components).
source: "design/medvita.figcraft, design/medvita-business.figcraft and design/medvita-nutri.figcraft (generated from the Skeleton design generator with the Medvita theme)"
colors:
  # Layer 2 — Medvita Theme (12 colour tokens: 7 brand + 5 identity)
  medvita-blue: "#1273c4"
  medvita-blue-hover: "#0f5ea1"
  medvita-blue-link: "#0f5ea1"
  medvita-blue-ink: "#0c4c81"
  medvita-blue-mist: "#f3f8fc"
  medvita-blue-mist-line: "#c9def0"
  medvita-blue-focus: "#1273c4"
  medvita-blue-night-text: "#418fd0"
  medvita-blue-night-focus: "#5ea0d7"
  medvita-blue-night-mist: "#0e2237"
  medvita-blue-night-mist-line: "#1b3a5c"
  medvita-blue-night-ink: "#7ab1de"
  identity-teal: "#035258"
  identity-teal-mist: "#e8f3f2"
  identity-teal-line: "#c5dedc"
  identity-teal-mid: "#2f8f88"
  identity-teal-soft: "#7fc4be"
  identity-teal-night: "#6cc0b9"
  identity-teal-night-mist: "#0c2a2c"
  # Layer 1 — Fixed Base Neutrals (Skeleton)
  ground: "#fafbfd"
  card: "#ffffff"
  wash: "#f1f5f9"
  line: "#e2e8f0"
  edge: "#7c8ba1"
  secondary: "#5b6b82"
  strong: "#475569"
  disabled: "#94a3b8"
  body: "#0f172a"
  night-ground: "#0a0c12"
  night-card: "#11141c"
  night-raised: "#1b2030"
  night-line: "#2a3142"
  night-edge: "#64748b"
  night-secondary: "#94a3b8"
  night-body: "#e2e8f0"
  night-ink: "#f1f5f9"
  night-neutral-fill: "#0d1018"
  # Layer 1 — Fixed Base State Tones (independent of theme)
  done-fill: "#dcfce7"
  done-border: "#bbf7d0"
  done-text: "#14532d"
  in-progress-fill: "#eff6ff"
  in-progress-border: "#bfdbfe"
  in-progress-text: "#1e40af"
  attention-fill: "#fef3c7"
  attention-border: "#fde68a"
  attention-text: "#92400e"
  attention-solid: "#d97706"
  failed-fill: "#fee2e2"
  failed-border: "#fecaca"
  failed-text: "#991b1b"
  failed-link: "#b91c1c"
  failed-solid: "#dc2626"
  neutral-fill: "#f8fafc"
  neutral-border: "#e2e8f0"
  neutral-text: "#0f172a"
  done-fill-night: "#052e16"
  done-border-night: "#14532d"
  done-text-night: "#86efac"
  in-progress-fill-night: "#0f1f3d"
  in-progress-border-night: "#1e3a8a"
  in-progress-text-night: "#93c5fd"
  attention-fill-night: "#3b2a06"
  attention-border-night: "#78350f"
  attention-text-night: "#fbbf24"
  failed-fill-night: "#3f0d0d"
  failed-border-night: "#7f1d1d"
  failed-text-night: "#fca5a5"
  failed-link-night: "#f87171"
  neutral-fill-night: "#0d1018"
  neutral-border-night: "#2a3142"
  neutral-text-night: "#e2e8f0"
  # Layer 1 — Fixed Base Categorical Palette (8 hues)
  type-blue: "#2563eb"
  type-green: "#16a34a"
  type-amber: "#d97706"
  type-red: "#e11d48"
  type-purple: "#7c3aed"
  type-teal: "#0d9488"
  type-gray: "#64748b"
  type-pink: "#db2777"
  type-blue-night: "#60a5fa"
  type-green-night: "#4ade80"
  type-amber-night: "#fbbf24"
  type-red-night: "#fb7185"
  type-purple-night: "#a78bfa"
  type-teal-night: "#2dd4bf"
  type-gray-night: "#94a3b8"
  type-pink-night: "#f472b6"
typography:
  headline:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 600
    lineHeight: "36px"
    letterSpacing: "-0.015em"
  title:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: "28px"
    letterSpacing: "-0.015em"
  section:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.0625rem"
    fontWeight: 600
    lineHeight: "24px"
  figure:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.5rem"
    fontWeight: 600
    lineHeight: "32px"
    fontFeature: "\"tnum\""
  description:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 400
    lineHeight: "22px"
  body:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: "20px"
  label:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.8125rem"
    fontWeight: 500
    lineHeight: "18px"
    letterSpacing: "0"
  caption:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: "16px"
  table-head:
    fontFamily: "IBM Plex Sans Variable, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: "16px"
  mono:
    fontFamily: "ui-monospace, Cascadia Mono, SF Mono, monospace"
    fontSize: "0.75rem"
    fontWeight: 400
    lineHeight: "20px"
rounded:
  marker: "6px"
  control: "8px"
  card: "12px"
  pill: "9999px"
spacing:
  tight: "6px"
  sm: "12px"
  md: "16px"
  lg: "24px"
  xl: "32px"
  page-end: "48px"
targets:
  row-action: "32px"
  filter-or-icon: "36px"
  button-or-field: "40px"
  mobile-min: "44px"
  table-row: "52px–60px"
  choice-card: "72px"
components:
  button-primary:
    backgroundColor: "{colors.medvita-blue}"
    textColor: "{colors.card}"
    rounded: "{rounded.control}"
    height: "40px"
    padding: "10px 16px"
    typography: "{typography.body}"
  button-primary-hover:
    backgroundColor: "{colors.medvita-blue-hover}"
  button-secondary:
    backgroundColor: "{colors.card}"
    textColor: "{colors.body}"
    rounded: "{rounded.control}"
    height: "40px"
    padding: "10px 16px"
    typography: "{typography.body}"
  button-secondary-hover:
    backgroundColor: "{colors.wash}"
  button-soft:
    backgroundColor: "{colors.medvita-blue-mist}"
    textColor: "{colors.medvita-blue-ink}"
    borderColor: "{colors.medvita-blue-mist-line}"
    rounded: "{rounded.control}"
    height: "32px"
    padding: "6px 12px"
    typography: "{typography.caption}"
  button-danger:
    backgroundColor: "{colors.failed-solid}"
    textColor: "{colors.card}"
    rounded: "{rounded.control}"
    height: "40px"
    padding: "10px 16px"
  button-danger-outline:
    backgroundColor: "{colors.card}"
    textColor: "{colors.failed-link}"
    rounded: "{rounded.control}"
    height: "40px"
    padding: "6px 12px"
  button-danger-outline-hover:
    backgroundColor: "{colors.failed-fill}"
  button-ghost:
    textColor: "{colors.medvita-blue-link}"
    rounded: "{rounded.control}"
    height: "40px"
    padding: "10px 16px"
  button-ghost-hover:
    backgroundColor: "{colors.medvita-blue-mist}"
  state-pill-done:
    backgroundColor: "{colors.done-fill}"
    borderColor: "{colors.done-border}"
    textColor: "{colors.done-text}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    typography: "{typography.caption}"
  state-pill-in-progress:
    backgroundColor: "{colors.in-progress-fill}"
    borderColor: "{colors.in-progress-border}"
    textColor: "{colors.in-progress-text}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    typography: "{typography.caption}"
  state-pill-attention:
    backgroundColor: "{colors.attention-fill}"
    borderColor: "{colors.attention-border}"
    textColor: "{colors.attention-text}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    typography: "{typography.caption}"
  state-pill-failed:
    backgroundColor: "{colors.failed-fill}"
    borderColor: "{colors.failed-border}"
    textColor: "{colors.failed-text}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    typography: "{typography.caption}"
  state-pill-neutral:
    backgroundColor: "{colors.neutral-fill}"
    borderColor: "{colors.neutral-border}"
    textColor: "{colors.neutral-text}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    typography: "{typography.caption}"
  marker:
    backgroundColor: "{colors.neutral-fill}"
    borderColor: "{colors.neutral-border}"
    textColor: "{colors.body}"
    rounded: "{rounded.marker}"
    padding: "2px 6px"
    typography: "{typography.caption}"
  card:
    backgroundColor: "{colors.card}"
    borderColor: "{colors.line}"
    rounded: "{rounded.card}"
    padding: "24px"
  input:
    backgroundColor: "{colors.card}"
    borderColor: "{colors.edge}"
    textColor: "{colors.body}"
    rounded: "{rounded.control}"
    height: "40px"
    padding: "10px 12px"
    typography: "{typography.body}"
  nav-link:
    textColor: "{colors.body}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
    typography: "{typography.body}"
  nav-link-active:
    backgroundColor: "{colors.medvita-blue-mist}"
    textColor: "{colors.medvita-blue-link}"
    leadingMark: "3px"
  counter:
    backgroundColor: "{colors.medvita-blue}"
    textColor: "{colors.card}"
    rounded: "{rounded.pill}"
    padding: "2px 6px"
    typography: "{typography.caption}"
  slot-option:
    textColor: "{colors.body}"
    rounded: "{rounded.control}"
    padding: "0 14px"
    height: "44px"
  slot-option-checked:
    backgroundColor: "{colors.medvita-blue-mist}"
    borderColor: "{colors.medvita-blue}"
    textColor: "{colors.medvita-blue-link}"
---

# Design System: Medvita

## Overview

**Source of truth:** the design system versioned in this repository under `design/` ([Design files](#design-files-design)), with no version number in its name (the version is the commit): `design/medvita.figcraft` (the Skeleton library in the Medvita theme, the Medvita Domínio page and every Core screen), `design/medvita-business.figcraft` and `design/medvita-nutri.figcraft` (the screens of the two add-ons) hold one frame per page template and are the reference for any new or changed screen. `design/medvita-telas.figcraft` is the former `v7` material, kept as history. Board names in this document are the frames of that historical file: `Cnn` is the frame `Core nn · …` of the page **Telas · Medvita Core** (for example `C01` = `Core 01 · Recepção do dia`), frames without a number are cited by their name (`Core · Paciente · Cadastro (abas + segmentado)`), `E0`–`E2` are the page **Extensão · Medvita** and `00`–`07` the foundation pages of the library. The Skeleton platform boards moved to `design/skeleton-telas.figcraft` in the Skeleton repository. Whenever a screen and this document diverge, update both in the same PR.

### Three-layer architecture

The system has three layers. The upper layer uses the lower one and never redefines it (`00 Capa e arquitetura`, `06 Contrato de tema e extensao`, `E0 Medvita tema e heranca`):

1. **Base (Skeleton core):** cool-slate neutrals, the five fixed state tones, the eight-hue categorical palette, typography (IBM Plex Sans in sentence case), spacing rhythm, radii, Fitts targets, every component and its states, screen patterns and the app shell. **Golden rule:** if a concept exists in both Skeleton and Medvita (shell, global search, context switcher, lists, forms, confirmation, steps, screen states, undo, live status, side panel, help), it lives in the Base and has one single form.
2. **Theme (Medvita):** the **only** values a product swaps — **12 colour tokens** (7 brand + 5 identity), the **logo** (light and dark), the **icon** and the **product name**. Neutrals, state tones, categorical hues, typography, spacing, radii and component shapes belong to the Base and are not part of the theme.
3. **Product extension (Medvita Core, Business and add-ons):** the rail items grouped **by subject** (never by suite), the context label ("Clínica"), the tabs and views of each area, clinical domain components built strictly from Base pieces and tokens (`Linha do dia`, time slots, appointment types, patient clinical strip, Business extension panels, conversations, charts), the clinical status vocabulary mapped onto the five fixed Base tones, and the clinical meanings of the eight Base categorical hues.

**Product Principles** (from `PRODUCT.md`, guiding screen content):
1. **A recepção primeiro** — who, with whom, when, how much: before anything else.
2. **O permanente aparece** — what cannot be undone warns before and shows after.
3. **Nada digitado se perde** — a refusal keeps the input and tells how to fix it.
4. **Consultório pequeno, sem treino** — plain words, few choices, sensible defaults, shortcuts for the rest.
5. **Papel é saída de primeira** — what the patient takes home prints whole and legally sound.

**What the theme may and may not change:** the Medvita theme (`med_patients/themes/medvita/`) swaps only the 12 colour tokens (brand colour via `tokens.brand_color`, identity teal tokens in `theme.css`), logo, icon and product name. Layout, screen structure and domain components belong to the apps' templates and to the Skeleton core (`alaorneto/skeleton#1280`). The direction rejects decorative gradients, stock illustrations, rainbow charts and vanity-number dashboards.

## Design files (`design/`)

The design files live in this repository, next to the code they describe. File names carry no version: the version is the commit.

| File | What it is | How it is made |
|---|---|---|
| `design/medvita.figcraft` | The Skeleton design system in the Medvita theme, published as a FigCraft library (cover, foundations, icons, components, screen patterns, themes, screen blocks and the **Domínio** page), plus one frame per page template of the Core apps, with phone and dark versions. | Generated by `design/tools/build_medvita.py`. Never edit by hand. |
| `design/medvita-business.figcraft`, `design/medvita-nutri.figcraft` | One frame per page template of Medvita Business and of Nutri, drawn only with instances of `medvita.figcraft`, which they use as library by a relative path: keep the three files in the same folder. | Generated by the same command. Never edit by hand. |
| `design/telas/{core,business,nutri}/*.jsonl` | The screens as data: one file per FigCraft page, one line per template. The frame is named `Title · template path`, which is how you go from the code to the drawing and back. | Edited by hand. |
| `design/medvita-telas.figcraft` | The former `v7` material: Core and Business screens and the Medvita extension boards (`E0`–`E2`). | History. Not a reference for new screens. |
| `design/tools/` | `build_medvita.py` (theme, logo mark, Domínio page, entry point), `medvita_pieces.py` (screen blocks only Medvita has: patient strip, schedule, video call, kiosk) and `medvita_rails.py` (rail items). | Versioned code. |
| `design/tools/.build/` | JSON scripts written by each build. | Ignored by git. |

### Core screens and where they live

The frames of the historical file `medvita-telas.figcraft`, kept because the issues of epic #317 cite them. In the current files the frame name already carries the template path. Every frame of the page **Telas · Medvita Core**, the screen that implements it and the issue of epic #317 that delivers it. Shell frames (rail, header, global search, help, mobile drawer, Plano e aplicativos) belong to the Skeleton core (`alaorneto/skeleton#1276`).

| Frame | Screen (template) | Issue |
|---|---|---|
| `Core 01 · Recepção do dia`, `Core 01b · … linha do dia aberta`, `Core · Recepção filtrada por contagem`, `Core 14 · … chegada registrada (desfazer)`, `Core 13 · … sem conexão`, `Core 08 · Recepção no celular (390)`, `Core 09`/`18`/`19` (dark) | `med_scheduling/reception.html` | #319 |
| `Core 02 · Agenda do dia`, `Core 07 · Confirmação de ação que não se desfaz` | `med_scheduling/day.html`, `confirm_cancel.html` | #320 |
| `Core 03 · Pacientes`, `Core 12 · … busca sem resultado`, `Core 11 · Cadastrar paciente`, `Core 04 · Paciente · Resumo`, `Core · Paciente · Cadastro (abas + segmentado)`, `Core 16`/`17` (dark) | `med_patients/list.html`, `form.html`, `summary.html`, `detail.html` | #321 |
| `Core · Prontuário do paciente (ações agrupadas)`, `Core · Atendimento em edição (menos botões)` | `med_records/patient_section.html`, `encounter_edit.html` | #322 |
| `Core 06 · Financeiro · Caixa do dia`, `Core · Financeiro · Contas a pagar (navegação em níveis)` | `med_finance/desk.html`, `bills.html` | #323 |
| `Core · Configuração da clínica (etapas e subetapas)`, `… no celular (390)` | `med_patients/clinic_setup.html` | #324 |
| `Core 15`/`20` Plano e aplicativos, `Core 21`/`22` Ajuda, `Core 23` Menu no celular, `Core · Busca global (Ctrl K)` | Skeleton shell | `alaorneto/skeleton#1276`, `#1278` |
| Screens without a frame of their own | every other template of the four apps | #325 |

### How Medvita extends Skeleton

Medvita changes only what the Skeleton theme contract allows: the **12 `tema/` colour tokens**, the **logo** and the **product name**. The Medvita file is therefore not drawn here: `build_medvita.py` runs the Skeleton generator (`design/tools/build_screens.py` of a Skeleton checkout, see the Skeleton `DESIGN.md`) with a `Product` carrying those three things, the Domínio page (`extra`), the Medvita blocks (`blocks`), the rail and the folder of screens. Base, state tones, categorical palette, type, spacing, every component and the screen patterns come from Skeleton unchanged, so a change to a Skeleton component reaches Medvita at the next build.

**Where a component goes:** a component goes to the Skeleton core whenever it could serve another project or app; Medvita works basically on theme customisation. The Domínio page holds only:

- **`Medvita/Faixa do paciente`**, the one Medvita component (age, allergies and continuous-use markers, current encounter), built from the Skeleton `Marcador`;
- Medvita's words on Skeleton components: the reception day schedule (Skeleton `Agenda/Linha do dia` with one resource per professional), the status vocabulary (Skeleton `Pílula de estado`), the appointment types (Skeleton `Marcador` in its neutral tone) and free slots (Skeleton `Horário`).

The day schedule started as a Medvita domain component and moved to Skeleton because any booking product can use them.

**Why a generated file and not an extended library collection:** FigCraft has libraries (`library.add`) and extended collections (`library.extendCollection`), but an extended collection only recolours layers bound to its own variables; components copied from a library keep the library's variables and ignore the extension's mode (tested: an imported primary button kept the Skeleton blue). Running the Skeleton generator with the Medvita theme gives Medvita the same components bound to its own variables, without copying any component code.

### Building and versioning

With FigCraft installed (`figcraft-cli` on PATH) and the Skeleton repository checked out next to this one:

```bash
py -3 design/tools/build_medvita.py                    # Skeleton at ../skeleton
py -3 design/tools/build_medvita.py --skeleton <path>  # any other checkout
py -3 design/tools/build_medvita.py --screens          # only the screens, reusing the last library
```

Use the Skeleton tag pinned by `.github/workflows/ci.yml`. The Core catalogue covers every page template in the four apps. Shared layouts such as `med_patients/setup_step.html` appear through the screens that extend them. Use the exact template path as `t` once a page ships. Give variants distinct frame names that include that path. Run `python -m pytest tests/test_design_screens.py -q` to check Core coverage and the frame names of all three products. For Business and Nutri, compare the catalogue with the page templates in their respective repositories when updating the reference.

The build rebuilds the three files from scratch and publishes `design/medvita.figcraft` as a library; it takes a few minutes. To change a screen, change its line in `design/telas/`. When the drawing is ahead of the code, the line says why: `change` (what gets better for the person), `scenarios` (the activities behind the change) and `code` (what the server still has to do). `core/00-inicio-por-perfil.jsonl` holds the home of each profile (doctor, nutritionist, reception, finance, owner). Rebuild after a Skeleton design change you want in Medvita, and after any change to `design/tools/`. Review the result by screenshots (light and dark) and `design.audit` before committing, and commit the data, the scripts and the `.figcraft` files together. The library id changes at every build, so a file that added the Medvita library adds it again afterwards.

### The `figcraft-sistema-de-design` skill

The `figcraft-sistema-de-design` skill (plugin of the same name) is the guide for working in FigCraft so that files stay reusable: variables with modes, frames, components, instances and variants, icons as components, named layers and lossless checks; it also documents the CLI, the MCP server and the `.figcraft` format. Use it (or read its `SKILL.md`) whenever you change `build_medvita.py` or a Skeleton component Medvita needs, create or review a Medvita screen in FigCraft, convert an unstructured drawing into components, or review a `.figcraft` visually. Prefer the `figcraft-cli` MCP server or CLI to the GUI: the result is reproducible.

## Colors

### Brand blue (7 theme tokens — clickable actions only)

The brand blue is **not** hard-coded in `theme.css`. `theme.json` declares `tokens.brand_color: "#1273c4"` so the Skeleton core generates the `--color-cobalt-50…950` scale and dark-mode accessible variants automatically. A clinic with its own brand colour overrides it by cascade order (`med_patients/tests/test_theme.py` refuses `--color-cobalt-*`, `--color-brand*`, `--color-fg-brand*` and `--color-focus` inside `theme.css`).

| Token | Usage | Light | Dark |
|---|---|---|---|
| `marca` | Primary button fill, active rail bar, counter fill, accent | `#1273C4` | `#1273C4` |
| `marca-hover` | Primary button hover/active | `#0F5EA1` | `#0F5EA1` |
| `link` | Links, active tabs, clickable breadcrumb trail | `#0F5EA1` | `#418FD0` |
| `marca-tinta` | Text on brand mist (active chip, soft button) | `#0C4C81` | `#7AB1DE` |
| `marca-névoa` | Active rail item, chosen choice card, checked time slot, soft button fill | `#F3F8FC` | `#0E2237` |
| `marca-névoa-linha` | Active chip border, soft button border | `#C9DEF0` | `#1B3A5C` |
| `foco` | 2 px focus ring (2 px offset) | `#1273C4` | `#5EA0D7` |

### Identity teal (5 theme tokens — identity only, never clickable)

The five identity tokens of the Medvita theme (Cores collection of `design/medvita.figcraft`, exposed to the apps as `--mv-identity`, `--mv-identity-mist`, `--mv-identity-line`, `--mv-identity-mid` and `--mv-identity-soft`):

| Token | Usage | Light | Dark |
|---|---|---|---|
| `identidade` | Avatar initials, icon tile foreground | `#035258` | `#6CC0B9` |
| `identidade-névoa` | Avatar and icon tile background | `#E8F3F2` | `#0C2A2C` |
| `identidade-linha` | Completed blocks in `Linha do dia`, previous period comparison | `#C5DEDC` | `#1E4D4A` |
| `identidade-média` | Meters, occupancy bars, secondary chart series | `#2F8F88` | `#4DB0A8` |
| `identidade-suave` | Tertiary chart series | `#7FC4BE` | `#2F8F88` |

### Fixed Base Neutrals (Skeleton — never redefined by a theme)

Cool slate in light mode, slate night in dark mode (`01 Fundamentos`, `03 Componentes modo escuro`):

- **Light:** `ground #FAFBFD` (page background), `card #FFFFFF` (cards, header, tables, fields), `wash #F1F5F9` (tracks, neutral hover, skeletons, quiet dividers), `line #E2E8F0` (1 px structural borders), `edge #7C8BA1` (control outlines, 3.46:1 on white), `secondary #5B6B82` (metadata, descriptions, labels, table heads), `strong #475569` (strong supporting text, control hover edge), `body #0F172A` (headings and body text). Disabled text: `#94A3B8`.
- **Dark:** `night-ground #0A0C12` (page background), `night-card #11141C` (cards, tables, header, fields), `night-raised #1B2030` (tracks, hover, skeletons), `night-line #2A3142` (1 px borders), `night-edge #64748B` (control outlines), `night-secondary #94A3B8` (secondary text), `night-body #E2E8F0` (body text), `night-ink #F1F5F9` (headings), `night-neutral-fill #0D1018` (neutral pill and table head). Card shadows switch off in dark mode.

### Five Fixed Base State Tones (never follow the theme)

The five state tones live in the Base and **never** track the theme colour (`01 Fundamentos`, `LEIA-ME.md` — a green theme cannot confuse "Em andamento" with "Feito"). In particular, **Em andamento** uses the fixed base blue, **not** `medvita-blue-mist`/`medvita-blue-ink`:

| Tone | Sense | Light (fill / text / border) | Dark (fill / text / border) |
|---|---|---|---|
| **Feito** (`success`) | Concluído, pago, ativo, confirmado | `#DCFCE7` / `#14532D` / `#BBF7D0` | `#052E16` / `#86EFAC` / `#14532D` |
| **Em andamento** (`info` / `brand` legado) | Acontecendo agora; informação neutra | `#EFF6FF` / `#1E40AF` / `#BFDBFE` | `#0F1F3D` / `#93C5FD` / `#1E3A8A` |
| **Atenção** (`warning`) | Pede ação de uma pessoa; pendente | `#FEF3C7` / `#92400E` / `#FDE68A` | `#3B2A06` / `#FBBF24` / `#78350F` |
| **Falha** (`danger`) | Recusado, bloqueado, irreversível | `#FEE2E2` / `#991B1B` / `#FECACA` | `#3F0D0D` / `#FCA5A5` / `#7F1D1D` |
| **Neutro** (`neutral`) | Rascunho, agendado, inativo, encerrado | `#F8FAFC` / `#0F172A` / `#E2E8F0` | `#0D1018` / `#E2E8F0` / `#2A3142` |

- **Failed Solid** (`#DC2626`) is the final destructive submit fill; **Failed Link** (`#B91C1C` light, `#F87171` dark) is `btn-danger-outline` and inline error text.
- **Attention Solid** (`#D97706`) is the 4 px leading edge reserved exclusively for the irreversible confirmation box.

### Fixed Base Categorical Palette & Clinical Meanings (`01`, `E1`)

Eight fixed Base hues (`blue #2563EB`, `green #16A34A`, `amber #D97706`, `red #E11D48`, `purple #7C3AED`, `teal #0D9488`, `gray #64748B`, `pink #DB2777`, with dark variants) paint **only** an 8 px round dot beside the written label — never a card fill or side stripe.

**Medvita does not colour appointment types (#317).** On the agenda colour already says the state of the appointment (`Confirmada` is green, `Faltou` is red); a type dot in the same row, red for `Retorno` beside a green `Confirmada`, made two colour codes compete and read as a state. So:

- The **type the clinic registered** (`Consulta`, `Retorno`, `Procedimento`, `Pré-natal`…) is its name in a **neutral pill** (`marker` in the neutral tone): no colour, no dot. The clinic names its types freely, so there is no icon to give them.
- What the **system knows** about an appointment is an **icon with its word**, in the text colour (icon in `--color-body-subtle`): `Encaixe` (`fit_in`, Tabler `clock-plus`), `Teleconsulta` (`telehealth`, `video`), `Prioritário` (`legal_priority`, `accessible`); the walk-in queue keeps its number. Never the icon alone.
- **Colour on the agenda is the state only**, through `status_badge` on the five fixed tones.

A type has no colour field; the stored key of older types is kept and never shown.

### Charts (`E2`)

Primary series in brand blue (`#1273C4`), comparison in slate or identity teal (`identidade-média`/`identidade-linha`); never rainbow palettes. Every plotted value is also readable as text.

### Named Colour Rules

- **The Blue Means Act Rule:** Brand blue appears only on primary buttons, links, focus rings, active rail/tabs, selected options, soft row buttons and counters — never on headings, resting icons, location lines or decorative backgrounds.
- **The Teal Means Identity Rule:** Identity teal appears only on avatars, icon tiles, completed blocks in `Linha do dia`, meters and secondary/tertiary chart series — never on anything clickable.
- **The One Sense Per Tone Rule:** The five state tones are fixed in the Base and carry one meaning each across Skeleton and Medvita. A failure is always red; nothing else is.
- **The Clinic Wins Rule:** The theme never declares `--color-cobalt-*`, `--color-brand*`, `--color-fg-brand*` or `--color-focus` in `theme.css`, so a clinic's own brand colour overrides them everywhere at once.

## Typography

One family, fixed in the Base: **IBM Plex Sans Variable** (self-hosted by Skeleton, weights 100–700, `font-display: swap`; `tokens.font: "default"`, `fonts: []`), plus system monospace (`ui-monospace`, Cascadia Mono, SF Mono) for codes, tokens, CPFs and seal digests. Hierarchy comes from weight (400, 500, 600) and size; all labels use sentence case; numbers use tabular numerals (`font-variant-numeric: tabular-nums`).

| Role | Size / Line height | Weight & notes | Usage |
|---|---|---|---|
| **Título da página (`h1`)** | `28 / 36 px` (`24 / 32` mobile) | `600`, `-0.015em` (`-0.4 px`) | One `h1` per page |
| **Título de bloco (`h2`)** | `18 / 28 px` | `600`, `-0.015em` (`-0.3 px`) | Block and card headings |
| **Título de seção** | `17 / 24 px` | `600` | Form section headings |
| **Número** | `24 / 32 px` | `600`, tabular | Stat values and totals |
| **Descrição** | `15 / 22 px` | `400`, `secondary` | One-sentence page description |
| **Corpo** | `14 / 20 px` (`16 px` inputs on mobile) | `400` (`500` on buttons & links) | Running copy, tables, controls |
| **Rótulo** | `13 / 18 px` | `500`, sentence case, no tracking | Field labels, metadata terms, rail group titles |
| **Legenda e cabeçalho de tabela** | `12 / 16 px` | `500` pills/markers, **`600` table headers**, sentence case | Pills, markers, counters, `thead` |
| **Mono** | `12 / 20 px` | `400`, monospace | Codes, tokens, hashes, seal digests |

**Named Typography Rules:** **The One Family Rule** (IBM Plex Sans only, no display font or font files in the theme), **The Sentence Case Rule** (base default; no uppercase or wide tracking on labels or headers), **The Tabular Figures Rule** (hours, amounts, table cells, stats, slots and counters align vertically; amounts right-aligned and non-wrapping).

## Layout, Shell & Navigation

### Spacing rhythm & Fitts targets (`01 Fundamentos`)

Base 4 px grid; proximity communicates grouping (Gestalt):
- **6 px:** label to field; field to help/error text.
- **12 px:** between buttons; between choice cards.
- **16 px:** between fields, grid gutter, list filter bar to table.
- **24 px:** title or tabs to content; internal card padding (20 px on phones).
- **32 px:** between content blocks; page header to first section (24 px on phones).
- **48 px:** breathing room at the end of the page.

Target heights (Fitts's Law):
- **32 px:** action inside a table row (`btn-soft`), filter chip.
- **36 px:** filter bar controls, header icon buttons.
- **40 px:** standard buttons and form inputs.
- **44 px:** time slot buttons and **minimum target height for every control on mobile**.
- **52–60 px:** clickable table rows.
- **72 px:** choice cards.

### App shell, context switcher, header & mobile drawer (`04`, `C01`, `C21`–`C23`)

- **Two-column shell:** full-height left rail (`sidebar`) + header + content area (1280 px max grid, 16/24/32 px gutters).
- **Context switcher (top of rail):** the **only** place to switch clinics or go to Platform Administration ("Suas clínicas" + "Administração da plataforma"). No rail item or header link duplicates context switching.
- **Global search (`Ctrl K`):** anchored to the rail divider (its left border extends the rail line), searching patients, appointments, charges, actions (`>`) and pages ("Ir para") via `POST` with CSRF (query never enters URLs or logs).
- **Header right utility bar (fixed order):** **Avisos, Tarefas, Ajuda, Conta** — 36 px icon buttons in this exact order across Skeleton and Medvita. Unread counters hide at zero.
- **Help center (`C21`–`C22`):** clicking **Ajuda** opens documentation with search, contextual articles for the page the user came from ("Sobre a página em que você estava"), popular articles, categories by topic, and support ticket creation ("Abrir chamado" / "Meus chamados").
- **Footer of rail:** **Configurações** stays fixed at the bottom of the left rail.
- **Mobile drawer (`C23`):** below 1024 px the rail becomes a drawer opened by the menu button. **Avisos, Tarefas e Ajuda** appear in a single row right below the context switcher, in the same order; all items have **44 px minimum height**.

### Subject-grouped rail — never by suite (`LEIA-ME.md`, `E0`, `C15`)

The Medvita left rail groups applications **by subject/domain, never by suite or plan** (replacing the previous suite-grouped menu):

| Group | Purpose | Apps |
|---|---|---|
| *(top)* | Home | **Início** |
| **Atendimento** | The patient at the clinic: when, who, clinical record | **Agenda médica**, **Pacientes**, **Prontuário**, **Telemedicina**, add-on nutricional (`med_nutrition`) |
| **Relacionamento** | Contact with the patient outside the consultation | **Mensagens**, **Portal do paciente** |
| **Gestão** | Money and numbers of the clinic | **Financeiro**, **Receita Saúde**, **Indicadores** |

Rules:
- **2 to 5 items per group:** a single-item group merges into the closest subject — while **Portal do paciente** is not contracted/available, **Mensagens** sits inside **Atendimento**.
- **Uncontracted apps do not appear in the rail:** the menu shows only what the clinic can use.
- **Plans, suites and add-ons live in Settings:** **Configurações › Plano e aplicativos** (`C15`) shows what the clinic subscribes to (Medvita Core, Medvita Business, Add-ons) and which menu group each app occupies.
- **New apps:** enter the group of the primary record they create (the nutritional add-on is clinical patient data → **Atendimento**).

### Navigation in three levels (`02`, `Core · Financeiro · Contas a pagar`, `Core · Paciente · Cadastro`) — *One Shape Per Level*

Never render two navigation levels with the same visual shape:
1. **Level 1 — Underlined tabs (`link-tabs`):** switch pages within an area (3 px brand bottom bar, 1 px base rule, 16 px icon, optional counter; up to 7 tabs visible, overflow in "Mais"). Examples: Agenda (`Dia · Recepção · Marcar · Lista de espera · Agendas · Configuração`), Financeiro (`Caixa · Contas a receber · Contas a pagar · Recibos · Contabilidade · Relatórios · Configuração`), Paciente (`Resumo · Consultas · Prontuário · Financeiro · Cadastro · Linha do tempo · Privacidade`).
2. **Level 2 — Segmented control (`segmented`):** switches views inside a tab (grey track, active white card, no icons). Replaces `patient-subtabs` under Paciente › Cadastro (`Dados pessoais · Responsáveis · Convênios · Consentimentos`, `Core · Paciente · Cadastro (abas + segmentado)`), powers Contas a pagar (`Contas · Fornecedores · Recorrentes`, `Core · Financeiro · Contas a pagar (navegação em níveis)`) and Prontuário (`Linha do prontuário · Documentos · Exames · Anexos`, `Core · Prontuário do paciente (ações agrupadas)`). Six or more views become in-page lateral sub-navigation.
3. **Level 3 — Filter chips (`filter-chips`):** 32 px toggle chips filtering the active list (active state: brand border, check mark, brand mist fill; up to 4 options as chips, more than 4 as 36 px filter controls).

### Reception first viewport (`C01`, `C01b`, `Core · Recepção filtrada por contagem`)

The reception screen opens directly on the day's queue:
1. **Linha do dia** (collapsed by default, showing "Agora · HH:MM" and free slots per professional; expands on demand to show the continuous timeline).
2. **Four clickable stat cards** with identity-teal icon tiles (`Aguardando`, `Em atendimento`, `Próximas hoje`, `A receber hoje`) — clicking a count filters the table immediately (`Core · Recepção filtrada por contagem`), highlighting the card with brand border and "Filtrando".
3. **Single table of today's appointments** with waiting time, type as a neutral pill with its written name, fixed status pill and `btn-soft` advancing action (`Chamar`, `Registrar chegada`, `Abrir atendimento`), plus the **"Ao vivo · atualizado às HH:MM"** indicator (`C13` shows **"Sem conexão · dados das HH:MM"** when offline).

### Mobile & Print

- **The No Sideways Page Rule:** lists stack into cards below 640 px (`table-scroll table-stack` with `data-label`); only justified dense tables scroll inside their card (`{# table-scroll only: reason #}`).
- **The Whole Document Rule:** print hides shell and navigation by class (`.app-header`, `.app-footer`, `.sidebar-wrapper`, `.link-tabs`, `.toolbar`, `.message`, `.<app>-no-print`), never bare HTML landmarks (`header`, `footer`, `nav`, `main`, `article`, `section`), keeping certificates, prescriptions, encounter copies and receipts whole (`@page { margin: 18mm 16mm }`).

## Elevation, Depth & Shapes

**The Borders Over Shadows Rule:** flat by default. Separation comes from 1 px `line` (`#E2E8F0` / `#2A3142`) borders and the step from `ground` (`#FAFBFD`) to `card` (`#FFFFFF`). Hairline lift (`shadow-card`) is subtle in light mode and off in dark mode; real shadow (`shadow-pop`) is reserved for floating menus, command palettes and dialogs.

- **Radii (fixed in Base):** `6 px` markers & seal box, `8 px` controls & time slots, `12 px` cards & tables, `9999 px` pills, counters & avatars.
- **Line style:** solid 1 px border for scheduled periods; dashed border for walk-in cards, ended periods or "Acrescentar" targets. The **only** coloured 4 px leading edge in the system is the irreversible confirmation box (`#D97706`).

## Components

### Actions, buttons & menus (`02`, `04`, `Core · Prontuário do paciente`, `Core · Atendimento em edição`)

- **One primary action per screen:** top right of the page header, or **last on the right of the sticky form action bar** (`btn-primary`, verb + object: "Marcar consulta", "Cadastrar paciente", "Salvar alterações"; never bare "Salvar", "Incluir", "Enviar").
- **Hierarchy:** at most 1 primary + 2 secondary buttons visible; remaining actions group into **"Novo"** (grouped by kind with single-key shortcuts such as `N` Atendimento, `D` Documento, `E` Pedido de exame, `Core · Prontuário do paciente (ações agrupadas)`) or **"…"** (`more-menu`), with destructive actions last after a separator in red.
- **Soft button (`btn-soft`, 32 px):** the **only** strong button inside a table row, reserved strictly for the advancing action that is not "open" (`Chamar`, `Receber`, `Atribuir pacote`).
- **Destructive actions:** `btn-danger-outline` opens the flow (isolated at the far end of form bars or danger zones); `btn-danger` is used exclusively on the final confirmation submit.

### Confirmation & Reversion — Four Tiers (`04 Padroes de tela`, `C07`, `C14`)

1. **Reversible → Toast (`Aviso`):** executes immediately without asking; shows toast with **"Desfazer"** for **8 seconds** and **`Ctrl Z`** (`C14` arrival registered).
2. **Costly to redo → Short dialog (`Diálogo`):** states what changes, verb button + "Cancelar".
3. **Irreversible → Confirmation page (`Página`):** 4 px amber-bar box ("O que muda, e não se desfaz"), automatic checks ("Conferência"), reason field when applicable, `btn-danger` with verb + "Cancelar" (`C07`).
4. **Destroys someone's data → Confirmation page + typed word (`Página + digitação`):** same page plus typing the requested confirmation word (validated on server) and recent authentication.

### Screen States, Live Indicator & Side Panel (`04`, `C12`, `C13`, Business side panel)

- **Five designed states for every screen:** (1) with data, (2) empty first use (explains purpose + first step), (3) empty by filter (echoes filter + "Limpar filtros", `C12`), (4) **skeleton loading** in the real table/card shape (never a bare centre spinner), (5) error ("Não carregou" + what wasn't lost + "Tentar de novo" + `request_id`) — plus **No access** (shows role + who can grant + "Pedir acesso").
- **Live indicator:** "Ao vivo · atualizado às HH:MM" / "Sem conexão · dados das HH:MM" on live operational screens (Recepção, Caixa).
- **Side panel (drawer):** contextual fixes that keep the list visible behind (e.g., the Business board fixing a rejected payer CPF in Receita Saúde), degrading to a dedicated page without JavaScript.

### Tables (`02`, `04`)

- **Table IS the card:** never wrap a table inside `.card`; the section heading goes above it (`section-heading`), and empty loops end with `components/empty-row.html` naming the concept icon and next step.
- **List bar:** search on the left, filters on the right — 36 px tall, 16 px above the table; active filters stay visible.
- **Clickable rows:** the entire row (52–60 px) opens the record, indicated by a trailing chevron `›` (no "Abrir" links). Buttons inside a row exist only for actions other than opening (`btn-soft` 32 px).
- **Columns:** primary name first (`cell-primary`), technical codes on second line (`cell-secondary`, never `<br>`), numbers right-aligned (`col-num`), dates via `|moment`, money via `|brl`, states via `status_badge`, headers `12/600` sentence case.

### Forms & Setup Wizard (`04`, `07`, `C11`, `Core · Configuração da clínica`)

- **Anatomy:** sections by context in titled cards (never a 1-field section), 12-column grid summing to 12, label above / help below, only optional fields marked "(opcional)" (never `*` legend), format example in placeholder, error replacing help with fix guidance.
- **Choices:** 2–5 options use `ChoiceCards` (72 px, icon + one-line description, sensible default checked where safe); 6+ options use searchable `select`.
- **Clinical reading shows only what was registered (#349):** a signed encounter, its print and the chart timeline keep the editor's order and widths, but an empty field is left out (never "—") and a section with nothing registered is not shown; the fields left are packed again so each line still sums to 12, the spare room going to the line's last field. Administrative views (patient record, settings) keep "—" for an empty value.
- **Numbers carry their unit inside the box (#350):** a number with a unit or a currency is a `UnitInput` (`med_patients.service_api`): the unit after the number ("°C", "mmHg", "min", "dias") or the prefix before it ("R$") sits inside the field in the subtle text colour, never typed nor sent, and is read with the field; the label has no "(unidade)". The empty field shows an example of the format ("36,5", "120/80", "0,00"); the help says the format and the range and, in a row of half the grid or less, shows while the field has focus. The optional mask lets in only what fits (digits, one comma, the field's decimals, the digits of its maximum; "365" becomes "36,5"), and leaving the field checks the range with the server's own message, replacing the help. The blood pressure is one control, "120/80".
- **Long clinical text is Markdown (#348):** every long text of the chart (section fields, the section's "Observações", addendum, lab indication) uses the core's Markdown editor with the closed list emphasis, underline, heading, lists and quote, and reads through the core's `markdown` filter with the same list.
- **Administrative long text is Markdown too (#375):** the notes of a patient, of a contact, of a consent's collection and the reception's note of an appointment use the same editor with only bold, italic and the two lists (no heading, link or quote), and read through the server's HTML of the same list; an old plain text keeps its line breaks.
- **Search fields are the core's and answer while typing (#351, #352, #378):** every search is a component of the core (`alaorneto/skeleton#1348`); no app keeps its own field, script or search route. No "Buscar" button beside a search box: the magnifier is inside it, and the term always goes by POST with the CSRF token, never into the URL or a log. Two patterns: *filter the table below* (patients, the chart's start page, receivables, payables, receipts, suppliers) is `skeleton/web/components/search-field.html` in a form marked `data-live-search`, the table itself changing as the person types; *choose in a field* (the patient of a booking, of the waitlist, of a new charge; the ICD-10 of a diagnoses card; the exams of a lab order) is the core's `LiveChoiceField` or `LiveMultipleChoiceField`, its combobox searching a route of the app and keeping the chosen ones inside the field. The server checks each value sent through the service, so a value typed outside the list is refused. The principal diagnosis is marked in a group of radio buttons right under the ICD-10 field, the first chosen until another is marked. Without the script, a list filter answers Enter and a choice field is a select of the current choice and the suggestions.
- **The lab order is written inside the encounter (#352):** the editor has a "Pedido de exames" card (panels, exam search, indication); the order is created by its first exam and issued with the signature, which the confirmation says. A refusal to issue leaves a draft and never undoes the signature.
- **The chart is one line of time (#354):** the "Prontuário" tab shows encounters, documents, lab orders and results together, newest first, under a month label, with filter chips (Tudo, Atendimentos, Documentos, Exames). Only the newest encounter is open, read as its page reads it; each older one is a single line (chief complaint · principal diagnosis) that opens in place with `<details>`, so the history is scanned without leaving the page and works without JavaScript. Documents and exams are their header only (code, date, state). Reading the page records each encounter in the trail; the cursor of "Registros mais antigos" is signed and carries no patient data.
- **The chart's line of time is a trail (#376):** three columns, "Quando" (day `14 dez` over hour `09:40`, in a `<time>` read before the card), the rail (one continuous 2 px line in `--color-default` from the first marker to the last, a 14 px marker per record in `--color-fg-brand`, full on the newest and hollow on the others, aligned with the card's title, decorative) and one card per record. The encounter card reads kind, "· author", code and the situation badge (Rascunho, Assinado, Adendo), then only the filled fields, and ends with "Abrir o atendimento": a card never ends with a border or a rule, the separator only goes between two sections. Months are labels on the rail. Under 640 px the "Quando" moves into the card above the title and the rail keeps the line on the left.
- **TUSS exams sit beside the markers (#353):** the exam search of a lab order offers the TUSS laboratory exams (ANS, table 22) after the catalog's markers; the item reads "term (TUSS code)", the code the health plan reads. Results are still entered by marker.
- **A LOINC code never stands alone (#377):** wherever a LOINC code shows, the official name of its term follows it ("LOINC 2345-7 · Glicose:MCnc:Pt:Sor/Plas:Qn", the pt-BR fully specified name, or the English long name for a term without translation); with the table not loaded the code is not shown. **Configurações › Prontuário › Bases de referência** lists the reference tables (CID-10, TUSS, LOINC) with version, size and a status badge ("Não carregado" in warning), and a card with the LOINC notice word for word, in English (`lang="en"`).
- **Support column & computed fields:** optional side column shows summary/preview or external rules (never a required field). System-computed fields (CEP address, slug, totals) arrive prefilled and stay editable.
- **Sticky action bar:** same order as the Skeleton base. Align the group to the **right**. Place an optional destructive action (`form-actions-end`) at the start, followed by "Cancelar" or "Voltar" and the primary action **last**. The auto-saved draft status stays visible. Confirmation pages, wizard steps and dialogs follow the same order. `Ctrl Enter` submits where appropriate; `data-warn-unsaved` warns on dirty leave.
- **Setup wizard (`Core · Configuração da clínica (etapas e subetapas)` and `… no celular (390)`):** long multi-step flows (such as **Configuração da clínica**: 4 stages, 10 steps) use vertical stages with substeps in a side rail (only current stage expanded, two-scale progress "4 de 10 passos" and "passo 3 de 4", estimated minutes per substep, completed stages collapse to a summary line with "Revisar"; compact segmented bar on mobile).

### Medvita Domain Components (`E1 Componentes de dominio`)

Every domain component is assembled exclusively from Base pieces and tokens. In `design/medvita.figcraft` (page Domínio), items 1 to 3 are Skeleton components with Medvita words (`Agenda/Linha do dia`, `Horário`, `Categoria`) and item 4 is the Medvita component `Medvita/Faixa do paciente`:

1. **Linha do dia (`E1`, `C01`, `C01b`):** card + legend + continuous hour grid (08h–18h) + one row per professional with room + vertical "Agora · HH:MM" line + blocks in Base state tones (`Aguardando` attention, `Em atendimento` in-progress, `Agendada` neutral), `identidade-linha` for `Concluída`, white for free time, `wash` for non-working blocks (`Almoço`, `Fechado`) + free slot count on the right. Collapsed by default with `Expandir`/`Recolher`.
2. **Horários livres (`E1`, `B04`):** secondary buttons 44 px tall (`slot-option`); selected slot takes `marca-névoa` fill and `marca` border.
3. **Tipos de consulta (`E1`):** the type's name in a neutral pill; fit-in, telehealth and priority as an icon with its word in the text colour. No colour: colour on the agenda is the state (#317).
4. **Faixa do paciente (`E1`, `Core · Prontuário do paciente`, `Core · Atendimento em edição`):** persistent clinical header card in Prontuário showing age, active allergies (attention markers), ongoing medications (in-progress markers), last encounter summary and current appointment context — always visible so the clinician never relies on memory.
5. **Vocabulário de situações (`E1` — mapped strictly onto the 5 fixed Base tones):**

| Area | Neutro | Atenção | Em andamento | Feito | Falha |
|---|---|---|---|---|---|
| **Agenda** | Agendada, Cancelada | Aguardando | Em atendimento | Confirmada, Concluída | Faltou |
| **Prontuário** | Rascunho | Alergia ativa *(marcador)* | Pronto para assinar | Assinado | — |
| **Financeiro** | — | Em aberto, Paga em parte, Vence hoje | — | Paga | Vencida |
| **Receita Saúde** | — | Aguardando emissão | — | Emitido | Recusado |
| **Mensagens** | Sem resposta | — | — | Entregue, Lida | Recusado |

*(Additional internal states such as active/inactive patient, waiting-list booked/expired, import progress, open/closed cash session, voided/reversed follow the same five-tone mapping via `status_badge` and `marker`.)*

6. **Seal and signature (paper & clinical):** signed encounter seal box in `wash` (`night-ground` dark), 1 px `line`, 6 px corners, monospace verification digest; unsigned draft warning in attention tint; voided receipt label in danger tint with receipt number and reason.

### Medvita Business Extension Patterns (`E2 Padroes do Medvita Business`)

Apps from Medvita Business plug into Core screens via Skeleton slots, events and service APIs using the same Base tokens:

- **Painel de extensão (`E2`):** a standard card with the app name (e.g., `Receita Saúde`, `Mensagens`, `Teleconsulta`), status/key metadata and one secondary action (`Ver recibo`, `Enviar lembrete agora`, `Entrar na sala`). **No suite badge and no "Business" marker:** to the user, it is all Medvita.
- **Conversa (`E2`, `B02`, `B05`):** flat bordered message bubbles (incoming on `card`, outgoing on `marca-névoa`), system events centred in `secondary` text, and the **channel always written in text** (`WhatsApp`, `SMS`, `E-mail`, `Link` — never an icon alone), with quick-reply templates ("Respostas prontas").
- **Indicadores (`E2`, `B03`):** stat cards with period delta + bar/comparison charts in brand blue (current period) and slate/identity teal (comparison), no rainbow colours, every number readable in text.
- **Portal do paciente (`B04`):** mobile-first 3-step booking flow (`1. Profissional`, `2. Horário`, `3. Seus dados`) with 44 px time slots and clear confirmation channel notice.

### Icons

**One concept, one icon** across the core and all Medvita apps (`#144`). Grid: 24 px, stroke **`1.75`** (`--icon-stroke`; `16 px` in controls/tabs, `20 px` in card/summary headings), decorative (`aria-hidden`) always paired with text or `aria-label`.

- **Icon library alignment:** The design boards illustrate with **Lucide** (`E2`); the current Medvita Core implementation draws domain concepts with **Tabler Icons v3.52.0** (MIT, `med_patients/LICENSES/tabler-icons.txt`) on the same 24 px stroke grid (`med_patients/templatetags/med_icons.py`, verified by `tests/test_icons.py`) alongside the Skeleton core's Heroicons. Any stroke/family convergence is tracked in `#318` and `alaorneto/skeleton#1275`.
- **One verb, one action icon:** save `check`, conclude `check-circle`, cancel/clear/dismiss `close`, back `arrow-left`, continue `arrow-right`, edit `pencil`, remove `trash`, deactivate/revoke `ban`, reactivate `restore`, end `archive`, swap/refresh `refresh`, see times `clock`, more `chevron-down` / `ellipsis`, next/previous `chevron-right`/`chevron-left`, download `download`, upload `arrow-up-tray`, pause/resume `player-pause`/`player-play`, print `printer`.
- **App menu icons (`<app>/icons/menu.svg`):** each app draws the icon of its main concept (`Agenda médica` schedule, `Pacientes` patient, `Prontuário` chart, `Financeiro` cash desk) inside its **subject group** in the rail. The suite mark `icon.svg` identifies `io.medvita.core` in **Configurações › Plano e aplicativos** (`C15`) and in `/platform/apps/`, not as a rail group header.

## Landing page (`med_patients/landings/medvita/`)

The public page of the instance (#452) is a landing page package of the core: its own HTML, CSS and JavaScript, isolated from the system. It is the only Medvita screen that does not use the shell or the Base components, so it repeats their values. It has no frame in `design/` yet.

**Idea:** the page walks through one day at the practice, from the 07:50 schedule to the cash desk closed at 18:10. The big clock follows the scroll; the times are the structure of the page, not decoration.

| Decision | Rule |
|---|---|
| Colours | The Medvita tokens in both schemes. Identity teal (`#035258`) paints the opening, the Business plan and the closing; blue stays on what is clicked. On teal, the primary button is white with blue ink and the secondary one is outlined |
| Brand mark | The logo mark at monumental scale is the only illustration. Its teal piece is the page ground, so the blue and green pieces look cut by it. Text never runs over the green |
| Type | IBM Plex Sans, carried by the package. Headline up to 84 px, sections up to 52 px, weight 600, tight tracking |
| Product mocks | Drawn in HTML with the real status vocabulary and the five fixed tones, always with fictitious names |
| Motion | The reception board runs by itself and has a pause button; the mark slides in once. Nothing moves with reduced motion |
| Without JavaScript | Everything is visible and every button works; both links, with and without Nutri, are shown |
| Content | No typed plan price, testimonial or customer number. Only features that exist in Core, Business or Nutri |

## Do's and Don'ts

### Do:
- **Do** keep the three-layer boundary: use Base neutrals, the five fixed Base state tones, the eight fixed Base categorical hues, IBM Plex Sans in sentence case and Base components; put only the 12 colour tokens (7 brand + 5 identity), logo and name in the Medvita theme.
- **Do** reserve brand blue strictly for clickable actions, links, focus, active nav/tabs, selected options, `btn-soft` and counters — and identity teal strictly for avatars, icon tiles, completed `Linha do dia` blocks, meters and secondary chart series.
- **Do** show every state through `status_badge` (on the five fixed Base tones, never tinting `Em andamento` with the brand colour) and every fixed attribute through `marker`.
- **Do** group apps in the rail **by subject** (`Atendimento`, `Relacionamento`, `Gestão`), hide uncontracted apps and put plans/suites/add-ons in **Configurações › Plano e aplicativos**.
- **Do** follow **One Shape Per Level** (underlined tabs → segmented control → filter chips) and give every screen one primary action (top right of header; last on the right of the sticky form bar).
- **Do** make the entire table row open the record (trailing chevron `›`), let the table be the card (never inside `.card`), end empty loops with `empty-row.html` + concept icon + next step, and use `btn-soft` (32 px) only for non-open advancing row actions.
- **Do** execute reversible actions immediately with an 8-second **Desfazer** toast (`Ctrl Z`), and apply the 4-tier confirmation ladder for costly, irreversible and data-destroying actions.
- **Do** design all five screen states (with data, empty first use, empty by filter, skeleton loading, error with `request_id`) plus No access, and show "Ao vivo" / "Sem conexão" on live operational screens.
- **Do** write dates with `|moment`, money with `|brl` in tabular figures, appointment types as a neutral pill (never a colour), and communication channels in explicit text.
- **Do** give every mobile control and time slot at least a 44 px target, and hide shell/navigation in print only by class.

### Don't:
- **Don't** group rail items by suite or show a "Medvita Business" group or "Business" badge on extension panels — to the user, it is all Medvita.
- **Don't** use identity teal on anything clickable, and **don't** paint headings, resting icons, location lines or decorative backgrounds in brand blue.
- **Don't** redefine Base neutrals, state tones, typography, spacing or radii in a product theme, and **don't** declare `--color-cobalt-*`, `--color-brand*`, `--color-fg-brand*` or `--color-focus` in `theme.css`.
- **Don't** tie the "Em andamento" state tone to the theme's brand colour.
- **Don't** stack two rows of tabs with the same visual shape (replace `patient-subtabs` with a level-2 segmented control) or add "Abrir" links when the row itself opens the record.
- **Don't** hand-write `badge`, `alert`, `empty-state` or `error-summary`, fix date formats (`|date:"d/m/Y"`), use `<br>` inside table cells, or put destructive verbs on non-destructive buttons.
- **Don't** use decorative gradients, stock illustrations, rainbow charts, bare centre spinners for table loading, or vanity-number dashboards.
- **Don't** hide bare HTML landmarks (`header`, `footer`, `nav`, `main`, `article`, `section`) in print CSS.
