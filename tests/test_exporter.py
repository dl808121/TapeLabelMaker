# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
import unittest
from pathlib import Path

from PIL import Image

from tapelabel import constants as C
from tapelabel.exporter import (ExportError, ExportTarget, convert_for_export,
                                export_images, find_cmyk_profile, targets_for)
from tests._tmp import make_tmpdir, drop_tmpdir


class ExporterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.img = Image.new("RGB", (C.CW, C.CH), (255, 255, 255))
        # black patch to check proper K generation under ICC
        cls.img.paste((0, 0, 0), (50, 50, 250, 250))
        cls.img.paste((200, 30, 50), (300, 300, 500, 500))

    def test_srgb_profile_embedded_for_rgb(self):
        out, icc = convert_for_export(self.img, "rgb")
        self.assertEqual(out.mode, "RGB")
        self.assertGreater(len(icc), 100)
        self.assertNotEqual(out.getpixel((60, 60)), (0, 0, 0, 0))  # still RGB triplet

    def test_cmyk_uses_real_icc_and_k_channel(self):
        if not find_cmyk_profile():
            self.skipTest("no system CMYK ICC on this machine")
        out, icc = convert_for_export(self.img, "cmyk")
        self.assertEqual(out.mode, "CMYK")
        self.assertGreater(len(icc), 1000)
        black = out.getpixel((60, 60))
        white = out.getpixel((10, 10))
        self.assertEqual(len(black), 4)
        # proper black generation: K dominant, not naive CMY-only black
        self.assertGreater(black[3], 200)
        self.assertLess(black[0] + black[1] + black[2], 100)
        self.assertEqual(white, (0, 0, 0, 0))
        # colour-managed conversion, not V25's K=0 naive output
        self.assertNotEqual(black, (0, 0, 0, 0))

    def test_roundtrip_formats_and_embedded_profiles(self):
        if True:
            d = make_tmpdir("export_")
            cases = [("png", "rgb", [("A", d / "a.png")]),
                     ("jpg", "rgb", [("A", d / "a.jpg")]),
                     ("jpg", "cmyk", [("A", d / "c.jpg")]),
                     ("tiff", "rgb", [("A", d / "a.tif")]),
                     ("tiff", "cmyk", [("A", d / "c.tif")])]
            for fmt, mode, files in cases:
                if mode == "cmyk" and not find_cmyk_profile():
                    continue
                targets = [ExportTarget(s, str(p)) for s, p in files]
                written = export_images({"A": self.img}, targets, fmt, mode)
                self.assertEqual(len(written), 1)
                p = Path(written[0])
                self.assertTrue(p.is_file())
                with Image.open(p) as im:
                    im.load()
                    self.assertEqual(im.size, (C.CW, C.CH))
                    self.assertEqual(im.mode, "CMYK" if mode == "cmyk" else "RGB")
                    self.assertGreater(len(im.info.get("icc_profile", b"")), 100)
                    self.assertAlmostEqual(float(im.info["dpi"][0]), C.DPI, delta=1.0)
            drop_tmpdir(d)

    def test_png_cmyk_is_rejected_before_touching_files(self):
        d = make_tmpdir("export_"); p = d / "bad.png"
        try:
            with self.assertRaises(ExportError) as cm:
                export_images({"A": self.img}, [ExportTarget("A", str(p))], "png", "cmyk")
            self.assertIn("PNG", str(cm.exception))
            self.assertFalse(p.exists())
        finally:
            drop_tmpdir(d)

    def test_two_sides_are_all_or_nothing_on_staging_failure(self):
        if True:
            d = make_tmpdir("export_")
            a = d / "out-A.png"; a.write_bytes(b"OLD-A")
            blocked = d / "blocked"
            blocked.write_text("not a directory")
            b = blocked / "out-B.png"   # parent is a file -> mkdir fails while staging B
            targets = [ExportTarget("A", str(a)), ExportTarget("B", str(b))]
            with self.assertRaises(ExportError):
                export_images({"A": self.img, "B": self.img}, targets, "png", "rgb")
            # existing A must not be overwritten if B could not even be staged
            self.assertEqual(a.read_bytes(), b"OLD-A")
            self.assertFalse(b.exists())
            # no temp leftovers in target dir
            leftovers = [x for x in d.iterdir() if x.name.endswith(".tmp") or x.name.endswith(".bak")]
            self.assertEqual(leftovers, [])
            drop_tmpdir(d)

    def test_two_sides_naming_and_success(self):
        if True:
            d = make_tmpdir("export_")
            targets = targets_for(str(d / "mix.png"), "png", ["A", "B"])
            self.assertEqual([Path(t.path).name for t in targets], ["mix-A.png", "mix-B.png"])
            single = targets_for(str(d / "one.png"), "png", ["B"])[0]
            self.assertEqual(Path(single.path).name, "one.png")
            # extension mismatch follows the selected format
            conv = targets_for(str(d / "foo.jpg"), "tiff", ["A", "B"])
            self.assertEqual([Path(t.path).name for t in conv], ["foo-A.tiff", "foo-B.tiff"])
            written = export_images({"A": self.img, "B": self.img}, targets, "png", "rgb")
            self.assertEqual(len(written), 2)
            self.assertTrue((d / "mix-A.png").is_file() and (d / "mix-B.png").is_file())
            self.assertFalse((d / "mix.png").exists())
            drop_tmpdir(d)


if __name__ == "__main__":
    unittest.main()
