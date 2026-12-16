"""Offline icon safety, provenance, format and optional raster-build checks."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import struct
import unittest
import xml.etree.ElementTree as ET


ASSETS = Path(__file__).resolve().parent / "assets"
COMMIT = "e38c1c2c9bce814509e68e0da4c02e1438d9231c"
ICON_NAMES = {
    "arrows-exchange", "sun", "moon", "shield-check", "lock", "refresh",
    "minus", "x", "chevron-down", "plug-connected",
}
SVG_NS = "{http://www.w3.org/2000/svg}"
HAS_PILLOW = importlib.util.find_spec("PIL") is not None


def png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise AssertionError("Expected a PNG with IHDR")
    return struct.unpack(">II", data[16:24])


class AssetTests(unittest.TestCase):
    def test_vendored_source_checksums_and_pinned_urls(self):
        manifest = json.loads((ASSETS / "SOURCES.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["commit"], COMMIT)
        expected = {f"icons/{name}.svg" for name in ICON_NAMES}
        expected.add("licenses/tabler-icons-MIT.txt")
        self.assertEqual(set(manifest["files"]), expected)
        for name, record in manifest["files"].items():
            with self.subTest(name=name):
                source = "LICENSE" if name.endswith(".txt") else name.replace("icons/", "icons/outline/")
                self.assertEqual(record["url"],
                                 f"https://raw.githubusercontent.com/tabler/tabler-icons/{COMMIT}/{source}")
                self.assertEqual(hashlib.sha256((ASSETS / name).read_bytes()).hexdigest(), record["sha256"])

    def test_full_license_and_attribution_are_present(self):
        license_text = (ASSETS / "licenses/tabler-icons-MIT.txt").read_text(encoding="utf-8")
        self.assertIn("Copyright (c) 2020-2026 Paweł Kuna", license_text)
        self.assertIn("Permission is hereby granted, free of charge", license_text)
        self.assertIn("THE SOFTWARE IS PROVIDED \"AS IS\"", license_text)
        self.assertTrue(license_text.rstrip().endswith("SOFTWARE."))
        notices = (ASSETS.parent / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn(COMMIT, notices)
        self.assertIn("stroke width from 2 to 2.25", notices)

    def test_all_svg_files_are_local_static_geometry(self):
        allowed = {"svg", "g", "path", "rect", "circle", "line", "polyline", "polygon", "ellipse", "title"}
        self.assertEqual({p.stem for p in (ASSETS / "icons").glob("*.svg")}, ICON_NAMES)
        for path in ASSETS.rglob("*.svg"):
            with self.subTest(path=path.name):
                raw = path.read_text(encoding="utf-8")
                self.assertNotIn("<!DOCTYPE", raw.upper())
                self.assertNotIn("<!ENTITY", raw.upper())
                root = ET.fromstring(raw)
                self.assertEqual(root.tag, SVG_NS + "svg")
                for node in root.iter():
                    self.assertIn(node.tag.removeprefix(SVG_NS), allowed)
                    for name, value in node.attrib.items():
                        local = name.rsplit("}", 1)[-1].lower()
                        self.assertFalse(local.startswith("on"))
                        self.assertNotIn(local, {"href", "src", "style"})
                        self.assertNotIn("url(", value.lower())
                        self.assertNotIn("javascript:", value.lower())

    def test_brand_palettes_and_original_glyph_paths(self):
        upstream = ET.parse(ASSETS / "icons/arrows-exchange.svg").getroot()
        original = [p.attrib["d"] for p in upstream.findall(SVG_NS + "path")]
        for name, base, blue in (("app-icon.svg", "#1e1e2e", "#89b4fa"),
                                 ("app-icon-latte.svg", "#eff1f5", "#1e66f5")):
            with self.subTest(name=name):
                root = ET.parse(ASSETS / name).getroot()
                self.assertEqual(root.find(SVG_NS + "rect").attrib["fill"], base)
                group = root.find(SVG_NS + "g")
                self.assertEqual(group.attrib["stroke"], blue)
                self.assertEqual([p.attrib["d"] for p in group], original)
        self.assertEqual((ASSETS / "favicon.svg").read_bytes(), (ASSETS / "app-icon.svg").read_bytes())

    def test_png_dimensions_and_rgba(self):
        expected = {f"app-icon-{size}.png": size for size in (16, 24, 32, 48, 64, 128, 256, 512)}
        expected.update({"app-icon.png": 256, "app-icon-latte.png": 256,
                         "favicon-16x16.png": 16, "favicon-32x32.png": 32,
                         "apple-touch-icon.png": 180})
        for name, size in expected.items():
            with self.subTest(name=name):
                data = (ASSETS / name).read_bytes()
                self.assertEqual(png_size(data), (size, size))
                self.assertEqual(data[24:26], bytes((8, 6)))  # 8-bit RGBA
        self.assertEqual((ASSETS / "app-icon.png").read_bytes(), (ASSETS / "app-icon-256.png").read_bytes())

    def test_ico_directory_and_real_embedded_frames(self):
        for name, sizes in (("app-icon.ico", (16, 24, 32, 48, 64, 128, 256)),
                            ("favicon.ico", (16, 32, 48))):
            with self.subTest(name=name):
                data = (ASSETS / name).read_bytes()
                self.assertEqual(struct.unpack_from("<HHH", data), (0, 1, len(sizes)))
                next_offset = 6 + 16 * len(sizes)
                for index, size in enumerate(sizes):
                    width, height, colors, reserved, planes, bits, length, offset = struct.unpack_from(
                        "<BBBBHHII", data, 6 + 16 * index)
                    self.assertEqual((width or 256, height or 256), (size, size))
                    self.assertEqual((colors, reserved, planes, bits), (0, 0, 1, 32))
                    self.assertEqual(offset, next_offset)
                    frame = data[offset:offset + length]
                    self.assertEqual(png_size(frame), (size, size))
                    self.assertEqual(frame, (ASSETS / f"app-icon-{size}.png").read_bytes())
                    next_offset += length
                self.assertEqual(next_offset, len(data))

    @unittest.skipUnless(HAS_PILLOW, "Pillow is an optional asset-build dependency")
    def test_pillow_decodes_each_ico_frame(self):
        from PIL import Image
        for name, count in (("app-icon.ico", 7), ("favicon.ico", 3)):
            with Image.open(ASSETS / name) as image:
                self.assertEqual(len(image.ico.sizes()), count)
                for size in image.ico.sizes():
                    frame = image.ico.getimage(size)
                    frame.load()
                    self.assertEqual(frame.size, size)
                    # Lanczos can leave a <=2/255 alpha fringe at 24 px.
                    self.assertLessEqual(frame.convert("RGBA").getpixel((0, 0))[3], 2)

    @unittest.skipUnless(HAS_PILLOW, "Pillow is an optional asset-build dependency")
    def test_offline_build_matches_committed_assets(self):
        import PIL
        from tools.build_icons import build_outputs, line_points
        with self.assertRaises(ValueError):
            line_points("M0 0C1 2 3 4 5 6")
        for name, expected in build_outputs().items():
            with self.subTest(name=name):
                actual = (ASSETS / name).read_bytes()
                # Codec output can change across Pillow versions; decoded pixels
                # remain a useful check outside the pinned release.
                if name.endswith(".png") and PIL.__version__ != "13.0.0":
                    from PIL import Image
                    with Image.open(io.BytesIO(actual)) as left, Image.open(io.BytesIO(expected)) as right:
                        self.assertEqual(left.tobytes(), right.tobytes())
                elif name.endswith(".ico") and PIL.__version__ != "13.0.0":
                    continue  # ICO frames are verified against their PNGs above.
                else:
                    self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
