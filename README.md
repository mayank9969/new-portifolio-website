# Maison Cécile — atelier de direction artistique

A single-page vintage-editorial portfolio for a fictional girl-led creative studio.
Built from scratch: plain HTML, CSS and vanilla JS. No build step, no dependencies,
no trackers, no cookies.

---

## Run it locally

Any static file server works. Pick one:

```bash
# Python (already installed on macOS / Linux)
cd new-portifolio-website
python3 -m http.server 8137

# or Node
npx serve -l 8137 .

# or PHP
php -S 0.0.0.0:8137
```

Then open <http://localhost:8137>.

> Opening `index.html` directly with `file://` also works, but a server is
> recommended so the `.webp` / `.jpg` `<picture>` fallbacks and the self-hosted
> fonts load exactly as they will in production.

---

## What's in the box

```
index.html              the whole page (semantic sections, inline SVG ornament sprite)
assets/css/style.css    the design system: tokens, layout, texture, motion
assets/js/main.js       smooth scroll, reveals, parallax, panels, menu, cursor
assets/fonts/           self-hosted woff2 (Bodoni Moda, EB Garamond, Pinyon Script,
                        Caveat, Courier Prime) — no Google Fonts request at runtime
assets/img/             aged-paper textures, photographic lace, stains, 16 photographs
```

---

## Design notes

**Palette** — deep warm brown ink `#3A2A1E` on bleached ivory `#EFE4CF`, with a
muted dusty rose `#B87F6B` and a faded sage `#87907A` used sparingly. No neon,
no gradients, no glassmorphism.

**Materiality** — the page is a sheet of paper. A tiled scan of aged stock
(`tex-paper-ivory.jpg`) plus two soft blotches (`stain-1/2.png`) give uneven
tonal variation; a fixed SVG fractal-noise overlay adds fibre and speckle on top
of everything, including the photographs. The dark bands are the same logic with
the dark stock and the real lace.

**Lace** — genuine photographic cotton lace, keyed to alpha and laid over the
page (`lace-band.png`, `lace-corner.png`, `lace-tile.png`). Not a CSS border.

**Typography** — five roles, never one font everywhere:

| role | face |
|---|---|
| display headlines | Bodoni Moda (high-contrast editorial serif) |
| body / lede | EB Garamond |
| accent headings | Pinyon Script |
| handwritten notes | Caveat |
| metadata | Courier Prime |

**Composition** — a 12-column off-grid: oversized type, deliberately asymmetric
image placement, overlapping prints with tape and mats, full-bleed photographic
interludes, and hard transitions between paper and dark stock.

---

## Interaction

- lerp-based smooth scrolling (disabled on touch and under `prefers-reduced-motion`)
- scroll-linked parallax on photographs, transform/opacity only
- gentle staggered reveals via `IntersectionObserver`
- project titles expand a full spec sheet — nothing on the page is a dead link
- mobile full-screen index panel
- social handles copy to clipboard with a handwritten confirmation
- letter sign-up validates and confirms inline
- a small ink-blot cursor follows the pointer on fine-pointer devices

Every anchor resolves to a real element, every image resolves, and the console
is clean.

---

## Accessibility & performance

- semantic landmarks, visible focus rings, `aria-expanded` on every toggle
- `prefers-reduced-motion` disables the smooth scroll, parallax and grain
- fonts are `font-display: swap` and preloaded; images are lazy below the fold
- WebP with JPEG fallbacks via `<picture>`
- no runtime third-party requests — works offline

---

## Credit

All copy, projects and imagery are original placeholders for a fictional studio.
Photographs and textures were generated for this build.
