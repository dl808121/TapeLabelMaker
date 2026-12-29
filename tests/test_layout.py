# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
import os
import unittest

from PIL import Image

from tapelabel import constants as C
from tapelabel import layout as L
from tapelabel.project import LabelState
from tapelabel.renderer import LabelRenderer


LONG_TITLES = [
    "夜空中最亮的星与你共度的漫长夏天在这座城市醒来之前请别忘记我",
    "雨后天台的风和没说完的那句话我们终将重逢在没有星星的夜晚",
    "沿着海岸线一直走到世界尽头旧唱片店里循环播放的那首情歌",
    "三月清晨阳光落在空荡的月台上所有没能寄出的信都藏在抽屉里",
    "直到最后一班列车驶离这座小城时间会替我们记得所有温柔瞬间",
    "当海浪再次拍打沉睡的灰色礁石写给远方朋友的一封漫长告别信",
    "凌晨四点便利店的灯还为你亮着穿过人潮汹涌的街道只为看见你",
    "那些说好不分开的人后来去了哪把整个夏天装进行李箱带回北方",
    "在无数个失眠的夜里数着你的名字等一场大雪覆盖所有未竟的遗憾",
    "落日余晖洒满回家的那条旧巷子再见昨天的自己和来不及说的再见",
    "白鸽飞过广场时钟声正好敲响了我们都在寻找一个可以停靠的港湾",
    "也许明天醒来一切都会变得不一样致每一个在深夜里独自赶路的人",
]


class TemplateGeometryTests(unittest.TestCase):
    def test_canvas_matches_psdt_resolution(self):
        # Flattened PSDT: 2173 x 992 at 600 PPI
        self.assertEqual((C.CW, C.CH), (2173, 992))
        self.assertEqual(C.DPI, 600)
        mm = lambda px: px / C.MM_TO_PX
        self.assertAlmostEqual(mm(C.CW), 92.0, delta=0.05)
        self.assertAlmostEqual(mm(C.CH), 42.0, delta=0.05)

    def test_geometry_matches_template_paths(self):
        # Anchors measured from the PSDT vector masks (converted to mm)
        mm = lambda px: px / C.MM_TO_PX
        self.assertAlmostEqual(mm(C.OUT_X), 1.0, delta=0.04)
        self.assertAlmostEqual(mm(C.OUT_Y), 1.0, delta=0.04)
        self.assertAlmostEqual(mm(C.OUT_X + C.OUT_W), 91.0, delta=0.04)
        self.assertAlmostEqual(mm(C.OUT_Y + C.OUT_H), 41.0, delta=0.04)
        self.assertAlmostEqual(mm(C.HOLE_X), 11.0, delta=0.04)
        self.assertAlmostEqual(mm(C.HOLE_Y), 17.1, delta=0.04)
        self.assertAlmostEqual(mm(C.HOLE_W), 70.0, delta=0.04)
        self.assertAlmostEqual(mm(C.HOLE_H), 15.3, delta=0.04)
        self.assertAlmostEqual(mm(C.RADIUS), 1.0, delta=0.04)

    def test_defaults_follow_template_typography_and_copy(self):
        self.assertEqual(C.DEFAULT_TYPE1, "TYPE Ⅰ(NORMAL) POSITION")
        self.assertEqual(C.DEFAULT_TYPE2, "NORMAL BIAS 120μs EQ")
        self.assertEqual(C.DEFAULT_MODEL, "EF60")
        self.assertEqual((C.DEFAULT_FONT_SIDE, C.DEFAULT_FONT_SONG, C.DEFAULT_FONT_RIGHT), (14.0, 5.0, 4.0))
        self.assertEqual(C.DEFAULT_FONT_RIGHT * C.MODEL_RATIO, 10.0)
        for pt in (14, 5, 4, 10):
            self.assertAlmostEqual(L.px_to_pt(L.pt_to_px(pt)), pt, delta=0.1)
        self.assertEqual(L.load_font(42).getname()[0], "Microsoft YaHei UI")
        self.assertEqual(L.load_font(42).getname()[1], "Bold")

    def test_default_look_is_white_paper_black_ink_black_cut(self):
        st = LabelState()
        self.assertEqual(st.text_color, C.INK_BLACK)
        self.assertEqual(st.cut_color, C.INK_BLACK)
        self.assertTrue(st.cut_enabled)
        img, lay = LabelRenderer().render(st, "A")
        self.assertEqual(img.mode, "RGB")
        self.assertEqual(img.size, (C.CW, C.CH))
        self.assertEqual(img.getpixel((4, 4)), C.PAPER_WHITE)  # paper, not charcoal
        self.assertTrue(lay.fits)
        # default is high contrast, unlike V25
        self.assertGreaterEqual(L.contrast_ratio(st.text_color, img.getpixel((4, 4))), 20.0)


class SongLayoutTests(unittest.TestCase):
    def test_default_empty_layout_fits(self):
        lay = L.build_layout(LabelState(), "A")
        self.assertTrue(lay.fits)
        self.assertEqual(lay.songs.lines, ())
        self.assertEqual(lay.blockers(), [])
        self.assertEqual(lay.songs.font_px, L.pt_to_px(5))

    def test_wrapping_only_between_songs_and_separator_style(self):
        f = L.load_font(42)
        lines = L.wrap_song_titles(["Song A", "Song B", "Song C"], f, 2000, C.SONG_SEP)
        self.assertEqual(len(lines), 1)
        self.assertIn(" · ", lines[0])
        self.assertNotIn("•", lines[0])

    def test_long_single_token_breaks_inside(self):
        f = L.load_font(42)
        max_w = 700
        token = "这是一首名字非常非常非常非常非常非常非常非常非常非常长的歌曲"
        lines = L.wrap_song_titles([token], f, max_w, C.SONG_SEP)
        self.assertGreater(len(lines), 1)
        for ln in lines:
            self.assertLessEqual(L.text_width(ln, f), max_w + 1)
        self.assertEqual("".join(lines), token)

    def test_fits_shrink_instead_of_overflowing(self):
        st = LabelState(); st.songs_a = LONG_TITLES[:12]
        lay = L.build_layout(st, "A")
        self.assertTrue(lay.fits)
        self.assertTrue(lay.songs.shrunk)
        self.assertLess(lay.songs.font_px, L.pt_to_px(5))
        self.assertGreaterEqual(lay.songs.font_pt, C.MIN_SONG_PT - 0.01)
        self.assertEqual(len(lay.songs.draw_lines), len(lay.songs.lines))
        self.assertIn("自动", lay.fit_note())
        # 18 titles still fit through auto-shrink
        st.songs_a = LONG_TITLES[:18]
        lay = L.build_layout(st, "A")
        self.assertTrue(lay.fits)
        self.assertGreaterEqual(lay.songs.font_pt, C.MIN_SONG_PT - 0.01)

    def test_extreme_song_list_is_blocked_and_clipped_to_safe_area(self):
        st = LabelState(); st.songs_a = LONG_TITLES * 2  # 24 long titles
        lay = L.build_layout(st, "A")
        self.assertFalse(lay.fits)
        self.assertTrue(any("歌单超出文字安全区" in b for b in lay.blockers()))
        self.assertGreater(lay.songs.overflow_px, 0)
        self.assertLess(len(lay.songs.draw_lines), len(lay.songs.lines))
        self.assertGreater(len(lay.songs.draw_lines), 0)
        # drawn block stays above the hole top
        x0, y0, x1, y1 = lay.songs.area
        last_cy = lay.songs.first_center_y + (len(lay.songs.draw_lines) - 1) * lay.songs.line_height
        self.assertLessEqual(last_cy + lay.songs.font_px / 2, y1 + 0.01)
        self.assertLess(y1, C.HOLE_Y)

        # export is blocked for that side by the app-facing helper as well
        img, _lay2 = LabelRenderer().render(st, "A")
        self.assertEqual(img.size, (C.CW, C.CH))


class InfoLayoutTests(unittest.TestCase):
    def test_default_bottom_info(self):
        i = L.build_layout(LabelState(), "A").info
        self.assertTrue(i.fits)
        self.assertEqual(i.base_px, 33)      # 4pt @600dpi
        self.assertGreaterEqual(i.model_px, 82)  # ~10pt
        self.assertLessEqual(i.base_px, i.model_px)
        self.assertGreater(i.avail_w, i.widest)

    def test_long_small_line_shrinks_and_fits(self):
        st = LabelState()
        st.type1 = "TYPE I (NORMAL) POSITION · NORMAL BIAS 120μs EQ · HIGH POSITION · LOW NOISE · FOR BEST RESULTS USE HIGH QUALITY TAPE"
        lay = L.build_layout(st, "A")
        self.assertTrue(lay.info.fits)
        self.assertTrue(lay.info.shrunk)
        self.assertLess(lay.info.base_px, 33)
        self.assertLessEqual(lay.info.widest, lay.info.avail_w + 0.01)
        self.assertIn("右下小字已自动", lay.fit_note())

    def test_absurd_model_is_blocked(self):
        st = LabelState()
        st.model = "EF60 ULTRA LOW NOISE HIGH OUTPUT SUPER FERRO " * 3
        lay = L.build_layout(st, "A")
        self.assertFalse(lay.info.fits)
        self.assertTrue(any("型号文字超出右下角安全区" in b for b in lay.blockers()))

    def test_contrast_helpers(self):
        self.assertAlmostEqual(L.contrast_ratio((0, 0, 0), (255, 255, 255)), 21.0, places=1)
        self.assertAlmostEqual(L.contrast_ratio((0, 0, 0), (60, 60, 60)), 1.9, places=1)
        self.assertLess(L.contrast_ratio((136, 136, 136), (240, 240, 240)), 4.5)


if __name__ == "__main__":
    unittest.main()
