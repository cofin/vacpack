---
type: reference
title: "Branding and Minimal README Conventions"
description: "Branding audit across public ecosystem marks, the standalone developer-tool identity pattern, and the Vacuum Pouch identity and minimal README for vacpack."
status: stable
tags: [branding, readme, docs, reference]
generated:
  by: "agent:bb-research"
  at: "2026-12-20T19:55:00Z"
verified:
  - by: "agent:bb-review"
    at: "2026-12-20T23:55:00Z"
    commit: "5e009ad"
sources:
  - id: litestar_branding
    resource: "https://github.com/litestar-org/branding"
    title: "Litestar organization branding system"
  - id: vacpack_logo
    resource: "repo:docs/assets/logo.svg"
    title: "vacpack Vacuum Pouch SVG mark"
  - id: vacpack_banner_light
    resource: "repo:docs/assets/banner-inline-light.svg"
    title: "vacpack light-theme inline banner"
  - id: vacpack_banner_dark
    resource: "repo:docs/assets/banner-inline-dark.svg"
    title: "vacpack dark-theme inline banner"
  - id: vacpack_readme
    resource: "repo:README.md"
    title: "vacpack minimalist README"
  - id: vacpack_zensical
    resource: "repo:zensical.toml"
    title: "vacpack Zensical site configuration"
---

# Branding and Minimal README Conventions

<!-- truth: start -->
- Public Litestar ecosystem projects (`advanced-alchemy`, `sqlspec`, `litestar-vite`, `litestar-queues`, `litestar-mcp`) share a `256x256` transparent monoline icon language (`stroke-width="14"`, rounded caps and joins, `#EDB641` gold).
- Inline lockup banners use `1600x388` (`viewBox="0 0 1200 291"`) with an outlined Inter Bold all-caps wordmark (`cap height = 82.0224`, `baseline y = 186.511200`).
- The standalone developer-tool pattern refines that layout: a transparent single-gesture stroke mark, a 3-stop theme-adaptive accent, a neutral `4x218` (`rx="2"`) divider (`#D4D4D8` light, `#52525B` dark), and crisp `#18181B` or `#FAFAFA` wordmarks.
- Minimalist READMEs span roughly 45 lines: a `<picture>` dark/light banner, one bold tagline, three short sections, zero badge walls, and a single footer links line.
- `vacpack` adopts a 2-path G1-smooth empty Heat-Sealed Vacuum Pouch mark (`256x256`, `stroke-width="16"`) with a 3-stop Electric Indigo palette (`#6366F1` universal, `#4338CA` light, `#818CF8` dark).
<!-- truth: end -->

## Ecosystem Brand Comparison

| Family | Standalone Mark Geometry | Palette Strategy | Inline Banner Lockup | README Pattern |
| --- | --- | --- | --- | --- |
| Litestar ecosystem[^litestar_branding] | `256x256` transparent monoline (`stroke-width="14"`, round caps/joins) | Shared `#EDB641` gold + `#202235` navy / `#FFFFFF` | `1600x388` (`viewBox="0 0 1200 291"`), mark `scale(0.85)`, vertical rule, outlined Inter Bold all-caps wordmark | Centered `<picture>` banner, tagline, badges, link bar, install, guides |
| Standalone developer tool | Transparent pure-stroke ribbon, zero box background, legible at `16x16` | 3-stop theme-adaptive accent, `#D4D4D8` / `#52525B` divider, `#18181B` / `#FAFAFA` wordmark | Same `1600x388` (`viewBox="0 0 1200 291"`) lockup with `4x218 rx="2"` divider and Inter Bold wordmark | ~45 lines: `<picture>` banner, one bold tagline, 2-sentence intro, 3 short sections, single footer links line |
| `vacpack`[^vacpack_logo] | `256x256` G1-smooth empty Heat-Sealed Vacuum Pouch (`stroke-width="16"`, 2 `<path>` elements) | 3-stop adaptive Electric Indigo (`#6366F1` universal, `#4338CA` light, `#818CF8` dark) matching `zensical.toml` indigo[^vacpack_zensical] | Identical `1600x388` (`viewBox="0 0 1200 291"`) lockup with light[^vacpack_banner_light] and dark[^vacpack_banner_dark] SVGs | Minimalist README[^vacpack_readme] with Install, Pack an app, How it works, and footer links |

## Design Rationale for `vacpack`

- **Visual metaphor**: An empty heat-sealed vacuum pouch with concave side walls and a top crimp seam depicts vacuum-packing directly. This avoids generic isometric shipping boxes.[^vacpack_logo]
- **Small-size legibility**: Using `stroke-width="16"` on `256x256` with an empty interior keeps the top seal and pinched waist crisp. It stays legible at `16x16` favicon and `28x28` Zensical navbar scales.[^vacpack_logo][^vacpack_zensical]
- **Contrast across themes**: Splitting the accent yields `#4338CA` on light surfaces (`8.6:1` on `#FFFFFF`) and `#818CF8` on dark surfaces (`6.9:1` on `#0D1117`). Universal transparent icons use `#6366F1`. This avoids low-contrast gold-on-white rendering while preserving kinship with public ecosystem banners.[^vacpack_banner_light][^vacpack_banner_dark]

## Confidence & Limitations

- Confidence: **high**, verified directly from SVG path geometry, commit history, and README sources across public ecosystem repositories.
- Limitation: The bold uppercase `K` glyph in `VACPACK` is constructed analytically to match Inter Bold (`700`) stem (`17.4187`) and diagonal proportions alongside exact `V`, `A`, `C`, and `P` outlines.
