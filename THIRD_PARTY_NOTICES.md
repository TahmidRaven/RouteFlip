# Third-party notices

## Tabler Icons — MIT

- Author: **Paweł Kuna** and Tabler Icons contributors.
- Copyright: **Copyright (c) 2020-2026 Paweł Kuna**.
- Project: <https://github.com/tabler/tabler-icons>
- Pinned upstream commit: `e38c1c2c9bce814509e68e0da4c02e1438d9231c`
  (2026-12-14; retrieved 2026-12-16).
- Source directory: [icons/outline at the pinned commit](https://github.com/tabler/tabler-icons/tree/e38c1c2c9bce814509e68e0da4c02e1438d9231c/icons/outline).
- Full, unmodified license: [`assets/licenses/tabler-icons-MIT.txt`](assets/licenses/tabler-icons-MIT.txt).
  The license was verified against both upstream `main/LICENSE` and the pinned
  commit's `LICENSE`; both state the copyright above.
- Exact raw source URLs and SHA-256 checksums: [`assets/SOURCES.json`](assets/SOURCES.json).

Vendored without modification in `assets/icons/`:
`arrows-exchange.svg`, `sun.svg`, `moon.svg`, `shield-check.svg`, `lock.svg`,
`refresh.svg`, `minus.svg`, `x.svg`, `chevron-down.svg`, `plug-connected.svg`.
Their upstream comments, path data, attributes and formatting are preserved.

### Adaptations

`assets/app-icon.svg`, `assets/app-icon-latte.svg`, `assets/favicon.svg`, and
their PNG/ICO derivatives adapt Tabler's `arrows-exchange` icon. The two glyph
paths are unchanged. RouteFlip adds a rounded square, applies the Catppuccin
Mocha or Latte base/blue palette, translates/scales the glyph, and changes its
stroke width from 2 to 2.25 for small-size legibility. `tools/build_icons.py`
performs these documented adaptations and raster/ICO exports offline.

All icons are sourced from the free MIT-licensed collection; no AI image
generation or paid stock assets were used. Catppuccin palette names and color
values reference <https://catppuccin.com/palette/>; no Catppuccin artwork or
software is bundled. Preserve this notice and the full Tabler MIT license when
distributing these assets or their derivatives.

## Electron and Chromium

Windows distributions bundle Electron **45.7.0** (MIT) and its Chromium/third-party
components. Electron's license and Chromium notices are retained by the packager
as `LICENSE.electron.txt` and `LICENSES.chromium.html` alongside the application.
Source: <https://github.com/electron/electron/tree/v45.7.0>.

## CPython — PSF License and included third-party notices

Windows distributions bundle the official **CPython 3.14.11 embeddable x64** runtime:
<https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip>.

Archive SHA-256: `52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964`.
The checksum is pinned from the adjacent official `.spdx.json` package record.
The runtime's full `LICENSE.txt` (PSF license and included third-party notices) is
preserved in `resources/runtime/python/` and in the persistent per-user runtime.
RouteFlip adjusts only `python314._pth` to add its bundled backend directory while
retaining isolated imports; CPython executable/DLL/standard-library files are not
modified. Build provenance and individual file hashes are included in
`resources/runtime/runtime-manifest.json`.
