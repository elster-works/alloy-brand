# Alloy Brand

![Alloy dark and light lockups above the brand color swatches](artwork/overview.svg)

Shared icons, wordmarks, color tokens, and sync tooling for Alloy ([alloy](https://github.com/elster-works/alloy) and [alloy-sync](https://github.com/elster-works/alloy-sync)). For Elster Works studio branding, see [elster-works/brand](https://github.com/elster-works/brand).

## Assets

All generated icons and artwork are checked in and indexed by SHA-256 in [`manifest.json`](manifest.json), so consumer repos pull them without installing build tools or cloning this repo.

### Icons

| File | Description |
| --- | --- |
| [`icons/mark.svg`](icons/mark.svg) | Monochrome glyph (`currentColor`, tight `viewBox`). Works in browsers and Rune without color overrides. |
| [`icons/mark-on-dark.svg`](icons/mark-on-dark.svg) | Glyph in dark accent (`#b4a1fc`). |
| [`icons/mark-on-light.svg`](icons/mark-on-light.svg) | Glyph in light accent (`#654abb`). |
| [`icons/app-icon.svg`](icons/app-icon.svg) | 512x512 rounded dark tile (`#0b0a0f`, `rx="112"`) with `#b4a1fc` glyph. |
| [`icons/app-icon-512.png`](icons/app-icon-512.png) | 512x512 32-bit RGBA PNG (app icon, Linux hicolor, `/favicon.ico`, T3 Code project icon). Also generated at `256`, `128`, `64`, `32`, `24`, and `16` px. |
| [`icons/app-icon.ico`](icons/app-icon.ico) | Multi-resolution Windows ICO (`16` through `128` uncompressed 32-bit BGRA DIB, `256` 32-bit RGBA PNG). |
| [`icons/apple-touch-icon.png`](icons/apple-touch-icon.png) | 180x180 full-bleed square `#0b0a0f` tile for iOS home screens. |

### Artwork and tokens

| File | Description |
| --- | --- |
| [`artwork/wordmark.svg`](artwork/wordmark.svg) | Adaptive dark/light horizontal lockup for READMEs (`prefers-color-scheme`). |
| [`artwork/wordmark-on-dark.svg`](artwork/wordmark-on-dark.svg) · [`PNG`](artwork/wordmark-on-dark.png) | Static dark-background horizontal lockup. |
| [`artwork/wordmark-on-light.svg`](artwork/wordmark-on-light.svg) · [`PNG`](artwork/wordmark-on-light.png) | Static light-background horizontal lockup. |
| [`tokens/palette.json`](tokens/palette.json) | Canonical backdrop, accent (hex and OKLCH), and wordmark ink colors. |
| [`tokens/mark.json`](tokens/mark.json) | Canonical glyph geometry (`viewBox`, stroke properties, SVG paths). |
| [`tokens/wordmark.json`](tokens/wordmark.json) | Outlined Mona Sans wordmark path and baseline metrics for the web app. |

## Keeping consumer repos in sync

Consumer repos keep their local asset copies checked in so offline builds (Nix, Cargo, Vite, Windows NSIS), GitHub READMEs, and T3 Code favicons work with no local clone of `alloy-brand`.

Each consumer pins the exact commit and per-file SHA-256 digests in a root `brand.json`:

```json
{
  "repo": "elster-works/alloy-brand",
  "ref": "<40-char commit SHA>",
  "files": {
    "assets/logo.svg": {
      "source": "icons/mark.svg",
      "sha256": "<sha256>"
    }
  }
}
```

### Local sync (no clone needed)

Run the stdlib-only Python sync script (`scripts/sync-brand.py` in each consumer repo, copied from [`scripts/sync.py`](scripts/sync.py)):

```sh
python3 scripts/sync-brand.py --check            # verify against pinned brand.json ref
python3 scripts/sync-brand.py --check --offline  # verify local files against brand.json hashes only
python3 scripts/sync-brand.py --sync             # re-download pinned ref and restore local files
python3 scripts/sync-brand.py --update           # update to latest main (or pass a tag/SHA)
```

The script fetches a single tarball from `codeload.github.com`, verifies every requested file against `manifest.json`, and writes only the mapped data files.

### CI verification

Pin the root composite action in consumer workflows:

```yaml
- uses: elster-works/alloy-brand@<action-commit-sha>
```

When `brand.json`'s `ref` matches the action's pinned commit SHA, verification reads directly from the checked-out action with no extra network fetch. When `brand.json`'s `ref` moves ahead of the action SHA, the action falls back to fetching that pinned commit's tarball, so routine brand updates never need to modify `.github/workflows/`.

## Rebuilding assets

Edit files under `tokens/` or `scripts/build.py`, then regenerate with Nix:

```sh
nix develop -c python3 scripts/build.py
nix flake check
```

## License

[MIT](LICENSE)
