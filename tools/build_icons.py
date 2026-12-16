"""Build RouteFlip's checked-in icons offline with Pillow (tested with 13.0.0).

Run: python tools/build_icons.py [--check]
Install the optional *build-only* dependency in a venv: pip install Pillow==13.0.0
No Cairo, browser, network access, or runtime application dependency is needed.
The small SVG rasterizer intentionally supports only the line-based Tabler
arrows-exchange glyph and our rounded tile, not arbitrary SVG input.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
PNG_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
FAVICON_SIZES = (16, 32, 48)
PALETTES = {"mocha": ("#1e1e2e", "#89b4fa"), "latte": ("#eff1f5", "#1e66f5")}
SVG_NS = "{http://www.w3.org/2000/svg}"


def verify_sources() -> None:
    """Refuse to build from locally modified vendored sources."""
    manifest = json.loads((ASSETS / "SOURCES.json").read_text(encoding="utf-8"))
    for name, record in manifest["files"].items():
        actual = hashlib.sha256((ASSETS / name).read_bytes()).hexdigest()
        if actual != record["sha256"]:
            raise ValueError(f"Vendored source checksum mismatch: {name}")


def brand_svg(theme: str) -> bytes:
    """Keep upstream path data verbatim; adapt only presentation and framing."""
    background, blue = PALETTES[theme]
    source = ET.parse(ASSETS / "icons" / "arrows-exchange.svg").getroot()
    paths = [node.attrib["d"] for node in source if node.tag == SVG_NS + "path"]
    if len(paths) != 2:
        raise ValueError("Expected the two upstream arrows-exchange paths")
    glyph = "\n".join(f'    <path d="{path}" />' for path in paths)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">\n'
        '  <title>RouteFlip</title>\n'
        '  <!-- Tabler Icons arrows-exchange, MIT; see THIRD_PARTY_NOTICES.md. -->\n'
        f'  <rect width="64" height="64" rx="16" fill="{background}" />\n'
        f'  <g transform="translate(8 8) scale(2)" fill="none" stroke="{blue}"\n'
        '     stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round">\n'
        f'{glyph}\n'
        '  </g>\n'
        '</svg>\n'
    ).encode("utf-8")


def line_points(path: str) -> list[tuple[float, float]]:
    """Parse M/L/H/V commands; reject curves and unsupported SVG syntax."""
    tokens = re.findall(r"[MmLlHhVv]|-?(?:\d*\.\d+|\d+)", path)
    remainder = re.sub(r"[MmLlHhVv]|-?(?:\d*\.\d+|\d+)|[\s,]", "", path)
    if remainder:
        raise ValueError(f"Unsupported SVG path syntax: {path}")
    points = []
    x = y = 0.0
    index = 0
    while index < len(tokens):
        command = tokens[index]
        if command not in "MmLlHhVv":
            raise ValueError(f"Expected an explicit SVG line command: {path}")
        index += 1
        count = 1 if command in "HhVv" else 2
        values = [float(value) for value in tokens[index:index + count]]
        if len(values) != count:
            raise ValueError(f"Incomplete SVG command: {path}")
        index += count
        if command in "MmLl":
            x, y = ((x + values[0], y + values[1]) if command.islower() else values)
        elif command in "Hh":
            x = x + values[0] if command.islower() else values[0]
        else:
            y = y + values[0] if command.islower() else values[0]
        if command in "Mm" and points:
            raise ValueError("Multiple subpaths are not supported")
        points.append((x, y))
    if len(points) < 2:
        raise ValueError("A stroked path needs at least two points")
    return points


def render_png(svg: bytes, size: int) -> bytes:
    """Rasterize the actual branded SVG geometry with 8x supersampling."""
    from PIL import Image, ImageDraw

    root = ET.fromstring(svg)
    tile = root.find(SVG_NS + "rect")
    group = root.find(SVG_NS + "g")
    if root.attrib.get("viewBox") != "0 0 64 64" or tile is None or group is None:
        raise ValueError("Expected the RouteFlip 64-unit SVG tile")
    if group.attrib["transform"] != "translate(8 8) scale(2)":
        raise ValueError("Unsupported glyph transform")
    extent = size * 8
    scale = extent / 64
    image = Image.new("RGBA", (extent, extent))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (0, 0, extent - 1, extent - 1),
        radius=float(tile.attrib["rx"]) * scale,
        fill=tile.attrib["fill"],
    )
    width = float(group.attrib["stroke-width"]) * 2 * scale
    radius = width / 2
    color = group.attrib["stroke"]
    for node in group:
        if node.tag != SVG_NS + "path":
            raise ValueError("Only line paths are supported in the glyph")
        points = [((8 + 2 * x) * scale, (8 + 2 * y) * scale)
                  for x, y in line_points(node.attrib["d"])]
        draw.line(points, fill=color, width=round(width))
        # Round endpoint caps and joins, as specified by the source SVG.
        for x, y in points:
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    image.save(output, format="PNG", compress_level=9)
    return output.getvalue()


def ico(pngs: dict[int, bytes], sizes: tuple[int, ...]) -> bytes:
    """Wrap lossless, independently rendered PNG frames in a Windows ICO."""
    directory = bytearray(struct.pack("<HHH", 0, 1, len(sizes)))
    payload = bytearray()
    offset = 6 + 16 * len(sizes)
    for size in sizes:
        data = pngs[size]
        dimension = 0 if size == 256 else size
        directory.extend(struct.pack("<BBBBHHII", dimension, dimension, 0, 0,
                                     1, 32, len(data), offset))
        payload.extend(data)
        offset += len(data)
    return bytes(directory + payload)


def build_outputs() -> dict[str, bytes]:
    verify_sources()
    dark_svg = brand_svg("mocha")
    light_svg = brand_svg("latte")
    pngs = {size: render_png(dark_svg, size) for size in PNG_SIZES}
    outputs = {f"app-icon-{size}.png": data for size, data in pngs.items()}
    outputs.update({
        "app-icon.svg": dark_svg,
        "app-icon-latte.svg": light_svg,
        "app-icon.png": pngs[256],
        "app-icon-latte.png": render_png(light_svg, 256),
        "app-icon.ico": ico(pngs, ICO_SIZES),
        "favicon.svg": dark_svg,
        "favicon.ico": ico(pngs, FAVICON_SIZES),
        "favicon-16x16.png": pngs[16],
        "favicon-32x32.png": pngs[32],
        "apple-touch-icon.png": render_png(dark_svg, 180),
    })
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify outputs without writing")
    args = parser.parse_args()
    try:
        outputs = build_outputs()
    except ImportError:
        parser.exit(2, "Build-only dependency missing: install Pillow==13.0.0 in a venv.\n")
    mismatches = []
    for name, data in outputs.items():
        destination = ASSETS / name
        if args.check:
            if not destination.exists() or destination.read_bytes() != data:
                mismatches.append(name)
        else:
            destination.write_bytes(data)
    if mismatches:
        print("Missing or stale generated assets: " + ", ".join(mismatches))
        return 1
    print(f"{'Verified' if args.check else 'Built'} {len(outputs)} icon assets (offline).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
