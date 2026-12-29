# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
import unittest
from pathlib import Path

from PIL import Image, ImageChops

from tapelabel import constants as C
from tapelabel.project import LabelState
from tapelabel.renderer import BackgroundError, BackgroundProvider, LabelRenderer
from tests._tmp import make_tmpdir, drop_tmpdir


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.dir = make_tmpdir("render_")
        self.provider = BackgroundProvider()

    def tearDown(self):
        drop_tmpdir(self.dir)

    def test_alpha_is_composited_on_white_not_black(self):
        rgba = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        for x in range(50, 100):
            for y in range(100):
                rgba.putpixel((x, y), (255, 0, 0, 255))
        p = self.dir / "alpha.png"; rgba.save(p)
        src = self.provider.load_source(str(p))
        self.assertEqual(src.mode, "RGB")
        self.assertEqual(src.getpixel((10, 10)), (255, 255, 255))  # was transparent -> paper white, not black
        self.assertEqual(src.getpixel((90, 10)), (255, 0, 0))
        # and through the normal label renderer too
        st = LabelState(); st.bg_path = str(p); st.bg_fit = "width"
        img, _ = LabelRenderer().render(st, "A")
        # transparent half should show white beneath wherever no text/line is drawn
        self.assertEqual(img.getpixel((100, 70)), (255, 255, 255))

    def test_exif_orientation_is_applied_before_sizing(self):
        rgb = Image.new("RGB", (200, 100), (255, 255, 255))
        for x in range(100):
            for y in range(100):
                rgb.putpixel((x, y), (255, 0, 0))
        exif = Image.Exif(); exif[274] = 6   # rotate 90° CW for display
        p = self.dir / "exif.jpg"; rgb.save(p, exif=exif)
        src = self.provider.load_source(str(p))
        self.assertEqual(src.size, (100, 200))   # swapped: portrait after transpose
        # EXIF 6 maps original top-left to displayed top-right -> the red half ends up on top
        top = src.getpixel((50, 20))
        self.assertGreater(top[0], 250)
        self.assertLess(top[1], 5)
        self.assertEqual(src.getpixel((50, 180)), (255, 255, 255))

    def test_missing_and_corrupt_background_raise_friendly_error(self):
        with self.assertRaises(BackgroundError) as cm:
            self.provider.load_source(str(self.dir / "nope.png"))
        self.assertIn("不存在", str(cm.exception))
        bad = self.dir / "bad.jpg"; bad.write_bytes(b"not an image")
        with self.assertRaises(BackgroundError) as cm:
            self.provider.load_source(str(bad))
        self.assertIn("无法读取", str(cm.exception))
        # renderer must not cache or crash the app for a bad path; exception is clean
        st = LabelState(); st.bg_path = str(bad)
        with self.assertRaises(BackgroundError):
            LabelRenderer().render(st, "A")

    def test_fit_modes_dimensions(self):
        src = self.dir / "wide.png"; Image.new("RGB", (200, 100), (10, 20, 30)).save(src)
        width = self.provider.get_scaled(str(src), "width", 100)
        cover = self.provider.get_scaled(str(src), "cover", 100)
        contain = self.provider.get_scaled(str(src), "contain", 100)
        self.assertEqual(width.size, (C.CW, round(100 * C.CW / 200)))
        self.assertGreaterEqual(cover.width, C.CW); self.assertGreaterEqual(cover.height, C.CH)
        self.assertLessEqual(contain.width, C.CW); self.assertLessEqual(contain.height, C.CH)
        self.assertTrue(contain.width == C.CW or contain.height == C.CH)
        self.assertEqual(contain.height, C.CH)  # this wide source is height-constrained
        zoom = self.provider.get_scaled(str(src), "width", 200)
        self.assertEqual(zoom.width, width.width * 2)
        self.assertLessEqual(abs(zoom.height - width.height * 2), 1)  # rounding only

    def test_deleting_background_invalidates_cached_render(self):
        p = self.dir / "gone.png"; Image.new("RGB", (40, 30), (10, 20, 30)).save(p)
        st = LabelState(); st.bg_path = str(p)
        r = LabelRenderer(); img, lay = r.render(st, "A"); self.assertTrue(lay.fits)
        p.unlink()
        with self.assertRaises(BackgroundError):
            r.render(st, "A")  # token changed -> cache must miss and raise, not serve stale image

    def test_offset_limits_follow_image_fit_and_zoom(self):
        p = self.dir / "sq.png"; Image.new("RGB", (100, 100), (30, 80, 160)).save(p)
        # 100x100, width-fit 100%: 2173px square -> ±92mm X, ±67mm Y
        self.assertEqual(self.provider.offset_limits_mm(str(p), "width", 100), (92.0, 67.0))
        # contain: 992x992px square inside the 92x42mm canvas -> ±67 / ±42mm
        self.assertEqual(self.provider.offset_limits_mm(str(p), "contain", 100), (67.0, 42.0))
        self.assertEqual(self.provider.offset_limits_mm(str(p), "cover", 100), (92.0, 67.0))
        # 200% doubles the scaled image, so the image can travel farther before leaving
        self.assertEqual(self.provider.offset_limits_mm(str(p), "width", 200), (138.0, 113.0))
        self.assertEqual(self.provider.offset_limits_mm(str(p), "contain", 200), (88.0, 63.0))

    def test_offset_limit_is_exactly_where_image_fully_clears_canvas(self):
        p = self.dir / "dark.png"; Image.new("RGB", (100, 100), (20, 40, 100)).save(p)
        for fit, zoom in (("width", 100), ("contain", 100), ("width", 200)):
            xlim, ylim = self.provider.offset_limits_mm(str(p), fit, zoom)
            for preview, canvas in ((False, (C.CW, C.CH)), (True, (640, 292))):
                white = Image.new("RGB", canvas, C.PAPER_WHITE)
                for axis, lim in (("x", xlim), ("y", ylim)):
                    kw = {"x_mm": lim if axis == "x" else 0.0, "y_mm": lim if axis == "y" else 0.0}
                    out = self.provider.get_layer(str(p), fit, zoom, kw["x_mm"], kw["y_mm"],
                                                   0, canvas, preview=preview)
                    self.assertIsNone(ImageChops.difference(out, white).getbbox(),
                                      f"{fit}/{zoom}/{axis} preview={preview} must be blank at its limit")
                    inner = {"x_mm": kw["x_mm"] - (0.2 if axis == "x" else 0),
                             "y_mm": kw["y_mm"] - (0.2 if axis == "y" else 0)}
                    visible = self.provider.get_layer(str(p), fit, zoom, inner["x_mm"], inner["y_mm"],
                                                       0, canvas, preview=preview)
                    self.assertIsNotNone(ImageChops.difference(visible, white).getbbox(),
                                         f"{fit}/{zoom}/{axis} preview={preview} must still show just inside the limit")
                    # negative boundary mirrors the positive one
                    neg = self.provider.get_layer(str(p), fit, zoom,
                                                   -kw["x_mm"], -kw["y_mm"], 0, canvas, preview=preview)
                    self.assertIsNone(ImageChops.difference(neg, white).getbbox())


class RenderTests(unittest.TestCase):
    def test_native_preview_uses_requested_size_but_full_dpi_layout(self):
        st = LabelState(); st.songs_a = ["Night Swimming", "Blue Hour"]
        r = LabelRenderer()
        preview, play = r.render_preview(st, "A", 640, 292)
        self.assertEqual(preview.size, (640, 292))
        # layout and validation are still computed with the 600 DPI metrics
        self.assertEqual(play.songs.font_px, 42)
        self.assertTrue(play.fits)
        self.assertEqual(preview.getpixel((4, 4)), C.PAPER_WHITE)
        full, lay = r.render(st, "A")
        self.assertEqual(full.size, (C.CW, C.CH))
        self.assertEqual(lay.songs.font_px, play.songs.font_px)
        # requesting the same preview again is a pure cache hit
        again, _ = r.render_preview(st, "A", 640, 292)
        self.assertIs(again, preview)

    def test_preview_mipmap_layer_matches_direct_layer_closely(self):
        d = make_tmpdir("previewlayer_")
        try:
            src = Image.new("RGB", (2400, 1600), (15, 25, 45))
            for x in range(0, 2400, 120):
                for y in range(0, 1600, 120):
                    src.paste((240, 120, 40) if ((x // 120 + y // 120) % 2 == 0) else (100, 150, 220),
                              (x, y, x + 120, y + 120))
            p = d / "pattern.png"; src.save(p)
            prov = BackgroundProvider()
            common = dict(fit="cover", zoom=150, x_mm=3, y_mm=-2, gloss=18)
            direct = prov.get_layer(str(p), canvas_size=(640, 292), preview=False, **common)
            preview = prov.get_layer(str(p), canvas_size=(640, 292), preview=True, **common)
            self.assertEqual(preview.size, (640, 292))
            self.assertEqual(direct.size, (640, 292))
            # Preview uses a 2x mipmap; compared with a direct high-quality resize
            # the mean difference is tiny (anti-alias differences at edges only).
            diff = Image.new("RGB", direct.size)
            from PIL import ImageChops, ImageStat
            diff = ImageChops.difference(direct, preview)
            mean = sum(ImageStat.Stat(diff).mean) / 3.0
            self.assertLess(mean, 8.0)
            # second preview call hits the finished layer cache
            again = prov.get_layer(str(p), canvas_size=(640, 292), preview=True, **common)
            self.assertIs(again, preview)
            self.assertGreaterEqual(len(prov._preview_masters), 1)
        finally:
            drop_tmpdir(d)

    def test_cut_width_changes_guides(self):
        st = LabelState()
        img1, _ = LabelRenderer().render(st, "A")
        st.cut_width_mm = 0.32
        img2, _ = LabelRenderer().render(st, "A")
        top1 = img1.crop((60, 15, 600, 40)); top2 = img2.crop((60, 15, 600, 40))
        black1 = sum(top1.convert("L").histogram()[:128])
        black2 = sum(top2.convert("L").histogram()[:128])
        self.assertGreater(black2, black1)

    def test_default_render_matches_template_canvas_and_is_mostly_white(self):
        img, layout = LabelRenderer().render(LabelState(), "B")
        self.assertEqual(img.size, (2173, 992))
        self.assertEqual(img.mode, "RGB")
        self.assertTrue(layout.fits)
        # white paper is the dominant colour now
        white = sum(1 for p in img.resize((217, 99)).getdata() if p == C.PAPER_WHITE)
        self.assertGreater(white / (217 * 99), 0.85)

    def test_cut_lines_follow_state_and_dash_gap(self):
        st = LabelState(); st.cut_enabled = False
        img_off, _ = LabelRenderer().render(st, "A")
        st.cut_enabled = True
        img_on, _ = LabelRenderer().render(st, "A")
        # turning guides off removes all black pixels outside the text areas
        band_off = img_off.crop((0, 0, C.CW, 45))
        band_on = img_on.crop((0, 0, C.CW, 45))
        self.assertEqual(band_off.getextrema()[0][0], 255)   # top band white when guides off
        self.assertEqual(band_on.getextrema()[0][0], 0)      # dashed black guides when on
        st.cut_dash_mm = 0.8
        img2, _ = LabelRenderer().render(st, "A")
        self.assertNotEqual(list(band_on.getdata()), list(img2.crop((0, 0, C.CW, 45)).getdata()))

    def test_overflow_is_not_painted_into_the_hole(self):
        from tests.test_layout import LONG_TITLES
        st = LabelState(); st.songs_a = LONG_TITLES * 2
        renderer = LabelRenderer(); img, lay = renderer.render(st, "A")
        self.assertFalse(lay.fits)
        # inspect the central hole band on the blank centre line: beyond side letter, no dark text pixels
        # (black cut line pixels are only on the boundary rows, so sample interior x range).
        y = C.HOLE_Y + C.HOLE_H // 2
        interior = img.crop((C.HOLE_X + 80, y - 5, C.HOLE_X + C.HOLE_W - 80, y + 6))
        # if text had overflowed into the opening, there would be dark pixels here; the safe layout stops above
        self.assertEqual(interior.getextrema()[0][0], 255)


if __name__ == "__main__":
    unittest.main()
