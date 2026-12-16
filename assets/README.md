# RouteFlip icons

These are real, free, non-AI assets. The ten SVGs in `icons/` are unmodified
Tabler Icons source files, pinned by commit and SHA-256 in `SOURCES.json`.
See `../THIRD_PARTY_NOTICES.md` and `licenses/tabler-icons-MIT.txt`.
The local `.gitattributes` preserves their exact bytes across Windows checkouts.

## Application and browser integration

- `app-icon.svg`: rounded Mocha tile, Catppuccin base `#1e1e2e`, blue `#89b4fa`.
- `app-icon-latte.svg`: Latte variant, base `#eff1f5`, blue `#1e66f5`.
- `app-icon.ico`: native Windows icon with 16/24/32/48/64/128/256 px frames.
- `app-icon.png`: 256 px RGBA fallback for Electron and other window APIs.
- `app-icon-{size}.png`: 16/24/32/48/64/128/256/512 px exports.
- `app-icon-latte.png`: 256 px light-theme variant.
- `favicon.svg`, `favicon.ico` (16/32/48 px), `favicon-16x16.png`,
  `favicon-32x32.png`, and `apple-touch-icon.png` (180 px): matching web assets.

The exchange glyph retains Tabler's original paths. Its blue stroke is 2.25
units, with round caps/joins, on a 64-unit rounded square. No lavender is used.
UI SVGs use `currentColor`; apply the active theme color when embedding inline
or as a CSS mask (an external `<img>` does not inherit the parent's text color).

## Rebuild and verify

Only the optional development build uses Pillow; the application needs no
image-generation libraries. No network access or downloads occur during builds.

```sh
python -m venv .venv-icons
# Windows:
.venv-icons/Scripts/python -m pip install Pillow==13.0.0
.venv-icons/Scripts/python tools/build_icons.py
.venv-icons/Scripts/python tools/build_icons.py --check
python -m unittest test_assets -v
```

Pillow 13.0.0 was used for the committed raster files; pin it for byte-for-byte
checks. The deliberately limited renderer reads the branded SVG's tile, colors,
transform, stroke width, and path data, then supersamples at 8x. It supports only
the line commands needed by this glyph and rejects unsupported path syntax.
Each ICO frame is rendered at its own size, not upscaled from a small PNG.
`test_assets.py` checks provenance, safety, dimensions and ICO contents with the
Python standard library; optional Pillow tests also verify decoding and rebuilds.
