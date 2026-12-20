---
type: Research
research_id: "branding-and-readme-conventions-20261220"
title: "Primary-Source Audit: Litestar & Flow Branding and Minimal README Conventions"
description: "Primary-source branding audit across Litestar ecosystem marks, Flow 0.41.0's transparent-stroke shift, and the resulting Vacuum Pouch identity and minimal README for vacpack."
scope: domain
status: stable
state: open
promoted_to: null
tags: [research, branding, readme, docs]
generated:
  by: "flow/research"
  at: "2026-12-20T19:55:00Z"
verified:
  - by: "agent:researcher"
    at: "2026-12-20T19:55:00Z"
sources:
  - id: litestar_branding
    resource: "https://github.com/litestar-org/branding"
    title: "Litestar organization branding system"
  - id: flow_repo
    resource: "https://github.com/cofin/flow"
    title: "Flow 0.41.0 transparent mark and minimal README"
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

# Primary-Source Audit: Litestar & Flow Branding and Minimal README Conventions

<!-- truth: start -->
- Litestar ecosystem projects (`advanced-alchemy`, `sqlspec`, `litestar-vite`, `litestar-queues`, `litestar-mcp`, `litestar-security`, `vertebra`) share a `256x256` transparent-canvas monoline icon language (`stroke-width="14"`, rounded caps/joins, `#EDB641` gold) paired with `1600x388` (`viewBox="0 0 1200 291"`) inline lockup banners using an outlined Inter Bold all-caps wordmark (`cap height = 82.0224`, `baseline y = 186.511200`).
- Flow 0.41.0 refined that pattern for standalone developer tools: a transparent single-gesture stroke mark with zero bounding box, a 3-stop theme-adaptive accent (`#0DAE9A` universal / `#006859` light / `#5FE3C9` dark), neutral `4x218` (`rx="2"`) vertical dividers (`#D4D4D8` light / `#52525B` dark), crisp `#18181B` / `#FAFAFA` wordmarks, and a ~45-line README with `<picture>` dark/light switching, one bold tagline, and zero badge walls.
- `vacpack` adopts a 2-path G1-smooth empty Heat-Sealed Vacuum Pouch monoline mark (`256x256`, `stroke-width="16"`) with a 3-stop Electric Indigo palette (`#6366F1` universal / `#4338CA` light / `#818CF8` dark), matching `1600x388` inline banners, and a Flow-style minimalist README.
<!-- truth: end -->

## Ecosystem Brand Comparison

| Family | Standalone Mark Geometry | Palette Strategy | Inline Banner Lockup | README Pattern |
| --- | --- | --- | --- | --- |
| Litestar ecosystem[^litestar_branding] | `256x256` transparent monoline (`stroke-width="14"`, round caps/joins) | Shared `#EDB641` gold + `#202235` navy / `#FFFFFF` | `1600x388` (`viewBox="0 0 1200 291"`), mark `scale(0.85)`, vertical rule, outlined Inter Bold all-caps wordmark | Centered `<picture>` banner, tagline, badges, link bar, install, guides |
| Flow 0.41.0[^flow_repo] | Transparent pure-stroke wave, zero box background, legible at `16x16` | 3-stop adaptive teal (`#0DAE9A` / `#006859` / `#5FE3C9`), `#D4D4D8` / `#52525B` divider, `#18181B` / `#FAFAFA` wordmark | Same `1600x388` (`viewBox="0 0 1200 291"`) lockup with `4x218 rx="2"` divider and Inter Bold wordmark | ~45 lines: `<picture>` banner, one bold tagline, 2-sentence intro, 3 short sections, single footer links line |
| `vacpack`[^vacpack_logo] | `256x256` G1-smooth empty Heat-Sealed Vacuum Pouch (`stroke-width="16"`, 2 `<path>` elements) | 3-stop adaptive Electric Indigo (`#6366F1` universal, `#4338CA` light, `#818CF8` dark) matching `zensical.toml` indigo[^vacpack_zensical] | Identical `1600x388` (`viewBox="0 0 1200 291"`) lockup with light[^vacpack_banner_light] and dark[^vacpack_banner_dark] SVGs | Flow-style minimalist README[^vacpack_readme] with Install, Pack an app, How it works, and footer links |

## Design Rationale for `vacpack`

- **Visual metaphor**: An empty heat-sealed vacuum pouch with concave inward-pulled side walls and a horizontal top crimp seam literally depicts vacuum-packing (an airtight vacuum inside) without recycling generic isometric shipping boxes.[^vacpack_logo]
- **Small-size legibility**: Using `stroke-width="16"` on `256x256` with an uncluttered empty interior keeps the top seal and pinched waist crisp at `16x16` favicon scale and `28x28` Zensical navbar scale.[^vacpack_logo][^vacpack_zensical]
- **Contrast across themes**: Splitting the accent into `#4338CA` on light surfaces (`8.6:1` on `#FFFFFF`), `#818CF8` on dark surfaces (`6.9:1` on `#0D1117`), and `#6366F1` for universal transparent icons avoids low-contrast gold-on-white rendering while preserving full visual kinship with the Flow and Litestar banner architecture.[^vacpack_banner_light][^vacpack_banner_dark]

## Confidence & Limitations

- Confidence: **high** (verified directly from SVG path geometry, commit history, and README sources across local Litestar, Vertebra, and Flow checkouts).
- Limitation: The bold uppercase `K` glyph in `VACPACK` is constructed analytically to match Inter Bold (`700`) stem (`17.4187`) and diagonal proportions alongside exact `V`, `A`, `C`, and `P` outlines extracted from the ecosystem banners.

[^litestar_branding]: `https://github.com/litestar-org/branding`
[^flow_repo]: `https://github.com/cofin/flow`
[^vacpack_logo]: `docs/assets/logo.svg`
[^vacpack_banner_light]: `docs/assets/banner-inline-light.svg`
[^vacpack_banner_dark]: `docs/assets/banner-inline-dark.svg`
[^vacpack_readme]: `README.md`
[^vacpack_zensical]: `zensical.toml`
