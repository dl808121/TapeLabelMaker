# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Headless-but-real Tk tests for the V26 interaction fixes."""
import unittest
import tkinter as tk
from unittest.mock import patch

from PIL import Image

import TapeLabelMaker as entry
from tapelabel import constants as C
from tapelabel.dialogs import ask_text_dialog
from tapelabel.presets import PresetStore
from tapelabel.project import LabelState
from tapelabel.ui import TapeLabelApp
from tests._tmp import make_tmpdir, drop_tmpdir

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


class UIBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        entry.enable_dpi_awareness()

    def _preset_store(self):
        return None

    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = TapeLabelApp(self.root, preset_store=self._preset_store())
        self.root.update()
        self.errors = []
        self.root.report_callback_exception = lambda e, v, tb: self.errors.append((e, v))

    def tearDown(self):
        try:
            self.app._closed = True
            self.root.update_idletasks()
            for job in (self.app._render_job, self.app._commit_job,
                        self.app._preview_job, self.app._drag_scroll_job):
                if job is not None:
                    try:
                        self.root.after_cancel(job)
                    except Exception:
                        pass
            self.root.destroy()
        except tk.TclError:
            pass

    def pump(self, seconds=0.08):
        import time
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            time.sleep(0.005)


class InputAndHistoryTests(UIBase):
    def test_numeric_typing_is_not_rewritten_and_commits_only_on_request(self):
        nf = self.app._number_fields["bg_zoom"]
        # with no background the adjustment controls are disabled by design
        self.assertIn("disabled", nf.entry.state())
        # pretend a background is present so the controls stay enabled after commits
        self.app.state.bg_path = "dummy-background.png"
        self.app._update_bg_controls_enabled()
        self.assertNotIn("disabled", nf.entry.state())
        self.assertEqual(self.app.state.bg_zoom, 100.0)
        self.assertEqual(nf.var.get(), "100")
        # Simulate typing 2, 0, 0: V25 used to rewrite after every KeyRelease.
        for prefix in ("2", "20", "200"):
            nf.var.set(prefix)
            self.assertEqual(nf.var.get(), prefix)  # still exactly what the user typed
            self.assertEqual(self.app.state.bg_zoom, 100.0)  # not applied live
        self.assertTrue(nf.commit())
        self.assertEqual(self.app.state.bg_zoom, 200.0)
        self.assertEqual(nf.var.get(), "200")
        self.assertAlmostEqual(self.app._dbl_vars["bg_zoom"].get(), 200.0)

        # Invalid input -> inline error + rollback to last valid, never default
        nf.var.set("abc")
        self.assertFalse(nf.commit())
        self.assertEqual(self.app.state.bg_zoom, 200.0)
        self.assertEqual(nf.var.get(), "200")
        self.assertIn("请输入", nf.error_text)
        self.assertIn("已恢复为 200", nf.error_text)
        # Out-of-range likewise does not silently clamp/apply
        nf.var.set("999")
        self.assertFalse(nf.commit())
        self.assertEqual(self.app.state.bg_zoom, 200.0)
        self.assertIn("20–400", nf.error_text)

    def test_x_offset_decimal_then_commit(self):
        nf = self.app._number_fields["bg_x"]
        self.app.state.bg_path = "dummy-background.png"
        self.app._update_bg_controls_enabled()
        for prefix in ("1", "1.", "1.5"):
            nf.var.set(prefix)
            self.assertEqual(nf.var.get(), prefix)
        self.assertTrue(nf.commit())
        self.assertEqual(self.app.state.bg_x, 1.5)

    def test_first_edit_undo_redo_and_redo_branch(self):
        self.app.v_model.set("EF61")
        self.assertEqual(self.app.state.model, "EF61")
        self.app.undo()  # must work immediately, without waiting 0.8 s
        self.assertEqual(self.app.state.model, "EF60")
        self.assertEqual(self.app.v_model.get(), "EF60")
        self.assertTrue(self.app.timeline.can_redo)
        self.app.redo()
        self.assertEqual(self.app.state.model, "EF61")
        # new edit after undo discards the old redo branch
        self.app.undo()
        self.app.v_model.set("EF62")
        self.app.undo()
        self.assertEqual(self.app.state.model, "EF60")
        self.app.redo()
        self.assertEqual(self.app.state.model, "EF62")
        self.assertFalse(self.app.timeline.can_redo)

    def test_history_is_disabled_correctly(self):
        self.assertIn("disabled", self.app.undo_btn.state())
        self.app.v_model.set("EF61")
        self.app.undo()
        self.assertIn("disabled", self.app.undo_btn.state())
        self.assertEqual(self.app.redo_btn.state(), ())
        self.app.redo()
        self.assertEqual(self.app.undo_btn.state(), ())
        self.assertIn("disabled", self.app.redo_btn.state())

    def test_undo_syncs_slider_and_number_fields(self):
        self.app._commit_number("bg_zoom", 200.0)
        self.assertAlmostEqual(self.app._dbl_vars["bg_zoom"].get(), 200.0)
        self.app.undo()
        self.assertEqual(self.app.state.bg_zoom, 100.0)
        self.assertAlmostEqual(self.app._dbl_vars["bg_zoom"].get(), 100.0)
        self.assertEqual(self.app._number_fields["bg_zoom"].var.get(), "100")
        self.app.redo()
        self.assertEqual(self.app.state.bg_zoom, 200.0)
        self.assertAlmostEqual(self.app._dbl_vars["bg_zoom"].get(), 200.0)

    def test_new_project_syncs_everything_and_only_prompts_when_dirty(self):
        # fresh project: no confirmation prompt
        with patch("tapelabel.ui.messagebox.askyesnocancel") as ask:
            self.app.new_project()
            ask.assert_not_called()
        # make it dirty, then ask: False -> discard (do not save)
        self.app.v_model.set("EF61")
        self.app._commit_number("bg_zoom", 250.0)
        with patch("tapelabel.ui.messagebox.askyesnocancel", return_value=False) as ask:
            self.app.new_project()
            ask.assert_called_once()
        self.assertEqual(self.app.state.model, "EF60")
        self.assertEqual(self.app.state.bg_zoom, 100.0)
        self.assertAlmostEqual(self.app._dbl_vars["bg_zoom"].get(), 100.0)
        self.assertEqual(self.app._number_fields["bg_zoom"].var.get(), "100")
        self.assertFalse(self.app.timeline.can_undo)
        self.assertFalse(self.app.timeline.can_redo)

    def test_new_project_cancel_keeps_content(self):
        self.app.v_model.set("EF61")
        with patch("tapelabel.ui.messagebox.askyesnocancel", return_value=None) as ask:
            self.app.new_project()
            ask.assert_called_once()
        self.assertEqual(self.app.state.model, "EF61")


class RenderingAndImportTests(UIBase):
    def test_extreme_song_list_warns_and_blocks_export(self):
        bad = LabelState()
        bad.songs_a = LONG_TITLES * 2  # 24 long titles -> does not fit at 3pt floor
        self.app.state = bad
        self.app._apply_state(bad.to_dict())
        self.app._render_now()
        blockers = self.app.export_blockers(["A"])
        self.assertTrue(any("歌单超出文字安全区" in b for b in blockers), blockers)
        self.assertIn("需处理", self.app._side_status_labels["A"].cget("text"))
        self.assertEqual(self.app._side_status_labels["B"].cget("fg") != self.app.palette["danger"], True)
        self.assertTrue(self.app._layouts["A"].songs.draw_lines)
        # all painted lines remain above the hole top (no silent bad export)
        lay = self.app._layouts["A"]
        last = lay.songs.first_center_y + (len(lay.songs.draw_lines) - 1) * lay.songs.line_height
        self.assertLessEqual(last + lay.songs.font_px / 2, C.HOLE_Y + 0.5)

    def test_normal_autofit_does_not_block_export(self):
        st = LabelState(); st.songs_a = LONG_TITLES[:12]
        self.app.state = st; self.app._apply_state(st.to_dict()); self.app._render_now()
        self.assertEqual(self.app.export_blockers(["A"]), [])
        self.assertTrue(self.app._layouts["A"].songs.shrunk)
        self.assertIn("已自动适配", self.app._side_status_labels["A"].cget("text"))

    def test_musicbrainz_import_is_undoable_and_updates_rows(self):
        msg = self.app.apply_musicbrainz_import(["Song A"], ["Song B", "Song C"], None)
        self.assertIn("A 面 1 首", msg)
        self.assertEqual(self.app.state.songs_a, ["Song A"])
        self.assertEqual(self.app.state.songs_b, ["Song B", "Song C"])
        self.assertEqual(self.app._song_vars["A"][0].get(), "Song A")
        self.assertEqual(len(self.app._rows["B"]), 2)
        self.app.undo()
        self.assertEqual(self.app.state.songs_a, [""] * 6)
        self.assertEqual(len(self.app._rows["B"]), 6)
        self.app.redo()
        self.assertEqual(self.app.state.songs_a, ["Song A"])

    def test_corrupt_background_does_not_crash_app_and_blocks_export(self):
        d = make_tmpdir("ui_")
        try:
            bad = d / "bad.jpg"; bad.write_bytes(b"this is not an image")
            self.app.state.bg_path = str(bad)
            self.app._apply_state(self.app.state.to_dict())
            self.app._render_now()  # must not raise
            self.assertIn("A", self.app._render_errors)
            self.assertIn("无法读取", self.app._render_errors["A"])
            self.assertIn("需处理", self.app._side_status_labels["A"].cget("text"))
            blockers = self.app.export_blockers(["A", "B"])
            self.assertTrue(any("无法读取背景图" in b for b in blockers), blockers)
            self.assertEqual(self.errors, [])
        finally:
            drop_tmpdir(d)

    def test_auto_ink_colour_follows_background_and_is_undoable(self):
        d = make_tmpdir("ui_autocolor_")
        try:
            dark = d / "dark.png"; Image.new("RGB", (64, 40), (8, 10, 18)).save(dark)
            light = d / "light.png"; Image.new("RGB", (64, 40), (244, 242, 238)).save(light)
            self.app.state.bg_path = str(dark)
            self.app._apply_state(self.app.state.to_dict())
            self.app._auto_text_color()
            self.assertEqual(tuple(self.app.state.text_color), (255, 255, 255))
            self.app._auto_cut_color()
            self.assertEqual(tuple(self.app.state.cut_color), (255, 255, 255))
            self.app.undo()  # undo the cut-colour change
            self.assertEqual(tuple(self.app.state.cut_color), (0, 0, 0))
            self.app.undo()  # undo the text-colour change
            self.assertEqual(tuple(self.app.state.text_color), (0, 0, 0))
            # on plain paper, black is the high-contrast choice
            self.app.state.bg_path = None
            self.app._apply_state(self.app.state.to_dict())
            self.assertEqual(self.app._suggest_text_color(), (0, 0, 0))
            self.app.state.bg_path = str(light)
            self.app._apply_state(self.app.state.to_dict())
            self.assertEqual(self.app._suggest_text_color(), (0, 0, 0))
        finally:
            drop_tmpdir(d)


class ProjectUiTests(UIBase):
    def test_save_then_open_roundtrip_via_ui(self):
        d = make_tmpdir("ui_project_")
        try:
            path = d / "demo.tapelabel.json"
            bg = d / "src.png"; Image.new("RGB", (30, 20), (10, 20, 30)).save(bg)
            self.app.v_model.set("EF61")
            self.app.v_type1.set("TEST LINE")
            self.app.state.bg_path = str(bg)
            self.app._apply_state(self.app.state.to_dict())
            with patch("tapelabel.ui.filedialog.asksaveasfilename", return_value=str(path)) as save_dlg:
                ok = self.app.save_project()
            self.assertTrue(ok)
            self.assertTrue(path.is_file())
            self.assertIn("已保存", self.app.project_label.cget("text"))
            self.assertEqual(self.app.state.to_dict(), self.app.saved_snapshot)

            # change the state, then open original again (discarding changes)
            self.app.v_model.set("CHANGED")
            with patch("tapelabel.ui.filedialog.askopenfilename", return_value=str(path)) as open_dlg, \
                 patch.object(self.app, "_confirm_discard", return_value=True):
                self.app.open_project()
            self.assertEqual(self.app.state.model, "EF61")
            self.assertEqual(self.app.state.type1, "TEST LINE")
            self.assertTrue(self.app.state.bg_path and Path(self.app.state.bg_path).is_file())
            self.assertEqual(self.app.v_model.get(), "EF61")
            self.assertEqual(self.app.project_label.cget("text"), "demo · 已保存")
        finally:
            drop_tmpdir(d)

    def test_close_asks_only_when_dirty(self):
        with patch("tapelabel.ui.messagebox.askyesnocancel") as ask:
            self.app._on_close()
            ask.assert_not_called()
        self.assertTrue(self.app._closed)
        # root already destroyed; no further UI assertions here


class PresetUiTests(UIBase):
    def _preset_store(self):
        self.preset_dir = make_tmpdir("preset_ui_")
        self.store = PresetStore(self.preset_dir / "presets.json")
        return self.store

    def tearDown(self):
        super().tearDown()
        drop_tmpdir(self.preset_dir)

    def test_text_preset_apply_and_undo(self):
        name = "SA90 · 二类带（High / 70μs）"
        self.assertIn(name, self.app._preset_widgets["text"]["combo"].cget("values"))
        self.app.v_text_preset.set(name)
        self.app._preset_apply("text")
        self.assertEqual(self.app.state.model, "SA90")
        self.assertEqual(self.app.state.type1, "TYPE Ⅱ (HIGH) POSITION")
        self.assertEqual(self.app.state.type2, "HIGH BIAS 70μs EQ")
        self.assertEqual(self.app.v_model.get(), "SA90")
        self.assertEqual(self.app._number_fields["font_right"].var.get(), "4")
        self.assertIn("SA90", self.app._preset_widgets["text"]["info"].cget("text"))
        self.app.undo()
        self.assertEqual(self.app.state.model, "EF60")
        self.assertEqual(self.app.v_type1.get(), "TYPE Ⅰ(NORMAL) POSITION")
        self.app.redo()
        self.assertEqual(self.app.state.model, "SA90")

    def test_create_update_delete_text_preset_persists(self):
        # change current fields first
        self.app.v_model.set("EF70")
        self.app.v_type2.set("NORMAL BIAS 120μs EQ · LOW NOISE")
        self.app._commit_number("font_right", 4.5)
        with patch("tapelabel.ui.ask_text_dialog", return_value="我的 EF70 预设"):
            self.app._preset_create("text")
        entry = self.store.find_by_name("text", "我的 EF70 预设")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["model"], "EF70")
        self.assertEqual(entry["font_right"], 4.5)
        self.assertEqual(self.app.v_text_preset.get(), "我的 EF70 预设")
        # reload from disk to prove persistence
        fresh = PresetStore(self.store.path)
        self.assertEqual(fresh.find("text", entry["id"])["model"], "EF70")
        # adjust and update existing
        self.app.v_model.set("EF75")
        with patch("tapelabel.ui.messagebox.askyesno", return_value=True) as ask:
            self.app._preset_update("text")
            ask.assert_called_once()
        self.assertEqual(PresetStore(self.store.path).find("text", entry["id"])["model"], "EF75")
        self.app._preset_apply("text")
        self.assertEqual(self.app.state.model, "EF75")
        # delete preset only (state must remain)
        with patch("tapelabel.ui.messagebox.askyesno", return_value=True):
            self.app._preset_delete("text")
        self.assertIsNone(self.store.find("text", entry["id"]))
        self.assertEqual(self.app.state.model, "EF75")
        self.assertNotIn("我的 EF70 预设", self.app._preset_widgets["text"]["combo"].cget("values"))

    def test_cut_preset_apply_update_and_width(self):
        name = "白色虚线 · 深色背景"
        self.app.v_cut_preset.set(name)
        self.app._preset_apply("cut")
        self.assertTrue(self.app.state.cut_enabled)
        self.assertAlmostEqual(self.app.state.cut_dash_mm, 0.45)
        self.assertAlmostEqual(self.app.state.cut_gap_mm, 0.20)
        self.assertAlmostEqual(self.app.state.cut_width_mm, 0.20)
        self.assertEqual(tuple(self.app.state.cut_color), (255, 255, 255))
        self.assertEqual(self.app._number_fields["cut_width_mm"].var.get(), "0.2")
        self.app.undo()
        self.assertEqual(tuple(self.app.state.cut_color), (0, 0, 0))
        self.assertAlmostEqual(self.app.state.cut_dash_mm, C.DEFAULT_CUT_DASH_MM)
        # edit parameter then persist it into the selected preset (long-term update)
        self.app.v_cut_preset.set(name)
        self.app._preset_apply("cut")   # start from the preset's values again after undo
        self.app._commit_number("cut_dash_mm", 0.55)
        with patch("tapelabel.ui.messagebox.askyesno", return_value=True):
            self.app._preset_update("cut")
        saved = PresetStore(self.store.path).find_by_name("cut", name)
        self.assertAlmostEqual(saved["cut_dash_mm"], 0.55)
        self.assertEqual(saved["cut_width_mm"], 0.20)

    def test_cut_preset_create_and_disabled_off_preset(self):
        self.app._commit_number("cut_dash_mm", 0.62)
        self.app._commit_number("cut_gap_mm", 0.22)
        self.app._commit_number("cut_width_mm", 0.28)
        with patch("tapelabel.ui.ask_text_dialog", return_value="我的刀模 B"):
            self.app._preset_create("cut")
        saved = self.store.find_by_name("cut", "我的刀模 B")
        self.assertIsNotNone(saved)
        self.assertAlmostEqual(saved["cut_dash_mm"], 0.62)
        self.assertAlmostEqual(saved["cut_width_mm"], 0.28)
        # built-in "off" preset turns guides off and can be undone
        self.app.v_cut_preset.set("不显示切割线（净图）")
        self.app._preset_apply("cut")
        self.assertFalse(self.app.state.cut_enabled)
        self.assertFalse(bool(self.app.v_cut_enabled.get()))
        self.app.undo()
        self.assertTrue(self.app.state.cut_enabled)

    def test_styled_preset_name_dialog(self):
        seen = {}

        def fill():
            tops = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
            seen["title"] = tops[0].title() if tops else None
            if not tops:
                return
            def walk(w):
                yield w
                for c in w.winfo_children():
                    yield from walk(c)
            ws = list(walk(tops[0]))
            es = [w for w in ws if w.winfo_class() == "TEntry"]
            es[0].delete(0, "end"); es[0].insert(0, "对话框返回值")
            btns = [w for w in ws if w.winfo_class() == "TButton" and w.cget("text") == "保存预设"]
            btns[0].invoke()

        self.root.after(100, fill)
        value = ask_text_dialog(self.app, "测试标题", "标题", "提示", "初始", "额外说明")
        self.assertEqual(value, "对话框返回值")
        self.assertEqual(seen.get("title"), "测试标题")


class BackgroundLimitsUiTests(UIBase):
    def setUp(self):
        self.bgdir = make_tmpdir("bglimit_ui_")
        self.photo = self.bgdir / "square.png"
        Image.new("RGB", (100, 100), (30, 80, 160)).save(self.photo)
        super().setUp()

    def tearDown(self):
        super().tearDown()
        drop_tmpdir(self.bgdir)

    def _load(self, fit="width", zoom=100.0, x=0.0, y=0.0):
        st = LabelState()
        st.bg_path = str(self.photo); st.bg_fit = fit; st.bg_zoom = zoom
        st.bg_x = x; st.bg_y = y
        self.app._apply_state(st.to_dict())
        self.root.update_idletasks()

    def test_dynamic_bounds_drive_fields_sliders_and_note(self):
        self._load("width", 100.0)
        self.assertEqual(self.app._bg_move_limits, (92.0, 67.0))
        nfx, nfy = self.app._number_fields["bg_x"], self.app._number_fields["bg_y"]
        self.assertEqual((nfx.lo, nfx.hi), (-92.0, 92.0))
        self.assertEqual((nfy.lo, nfy.hi), (-67.0, 67.0))
        self.assertAlmostEqual(float(self.app._bg_scales["bg_x"].cget("from")), -92.0)
        self.assertAlmostEqual(float(self.app._bg_scales["bg_x"].cget("to")), 92.0)
        self.assertAlmostEqual(float(self.app._bg_scales["bg_y"].cget("from")), -67.0)
        self.assertAlmostEqual(float(self.app._bg_scales["bg_y"].cget("to")), 67.0)
        note = self.app._bg_note.cget("text")
        self.assertIn("当前移动上限", note)
        self.assertIn("X ±92 mm", note)
        self.assertIn("Y ±67 mm", note)
        self.assertIn("刚好完全移出", note)

    def test_offsets_beyond_old_20mm_are_accepted_up_to_exact_limit(self):
        self._load("width", 100.0)
        nf = self.app._number_fields["bg_x"]
        nf.var.set("80.0")
        self.assertTrue(nf.commit())
        self.assertEqual(self.app.state.bg_x, 80.0)
        # boundary 92.0 is accepted through the real NumberField
        nf.var.set("92")  # Y is also not limited to 20 mm
        self.assertTrue(nf.commit())
        self.assertEqual(self.app.state.bg_x, 92.0)
        nfy = self.app._number_fields["bg_y"]
        nfy.var.set("60.0")
        self.assertTrue(nfy.commit())
        self.assertEqual(self.app.state.bg_y, 60.0)
        # one step beyond the boundary is rejected, with inline range message
        nf.var.set("92.1")
        self.assertFalse(nf.commit())
        self.assertEqual(self.app.state.bg_x, 92.0)
        self.assertIn(f"{nf.fmt(nf.lo)}–{nf.fmt(nf.hi)}", nf.error_text)

    def test_zoom_change_recomputes_limits_and_clamps_when_shrinking(self):
        self._load("width", 100.0)
        nf = self.app._number_fields["bg_x"]
        nf.var.set("92"); self.assertTrue(nf.commit())
        self.app._commit_number("bg_zoom", 200.0)
        self.assertEqual(self.app._bg_move_limits, (138.0, 113.0))
        self.assertEqual((nf.lo, nf.hi), (-138.0, 138.0))
        self.assertAlmostEqual(float(self.app._bg_scales["bg_x"].cget("to")), 138.0)
        self.assertEqual(self.app.state.bg_x, 92.0)   # still inside larger bounds
        nf.var.set("138"); self.assertTrue(nf.commit())
        self.assertEqual(self.app.state.bg_x, 138.0)
        # zooming back out via the slider shrinks the allowed travel and
        # must clamp old X automatically in fields/DoubleVar too
        self.app._on_slider("bg_zoom", 100.0)
        self.assertEqual(self.app._bg_move_limits, (92.0, 67.0))
        self.assertEqual(self.app.state.bg_x, 92.0)
        self.assertEqual(nf.var.get(), "92")
        self.assertEqual(nf.last_valid, 92.0)
        self.assertAlmostEqual(self.app._dbl_vars["bg_x"].get(), 92.0)
        self.assertAlmostEqual(float(self.app._bg_scales["bg_x"].cget("to")), 92.0)

    def test_fit_change_recomputes_limits_and_clamps_offset(self):
        self._load("width", 100.0, x=80.0, y=60.0)
        self.assertEqual(self.app.state.bg_x, 80.0)
        self.assertEqual(self.app.state.bg_y, 60.0)
        self.app.v_bg_fit.set("contain")
        self.app._on_fit_changed()
        self.assertEqual(self.app._bg_move_limits, (67.0, 42.0))
        self.assertEqual(self.app.state.bg_x, 67.0)
        self.assertEqual(self.app.state.bg_y, 42.0)
        self.assertEqual(self.app._number_fields["bg_x"].var.get(), "67")
        self.assertEqual(self.app._number_fields["bg_y"].var.get(), "42")
        self.assertAlmostEqual(float(self.app._bg_scales["bg_y"].cget("to")), 42.0)
        note = self.app._bg_note.cget("text")
        self.assertIn("X ±67 mm", note)
        self.assertIn("Y ±42 mm", note)

    def test_loading_project_with_offsets_over_new_limit_is_clamped(self):
        st = LabelState(); st.bg_path = str(self.photo); st.bg_fit = "contain"; st.bg_zoom = 100.0
        st.bg_x = 150.0; st.bg_y = -100.0
        self.app._apply_state(st.to_dict())
        self.assertEqual(self.app._bg_move_limits, (67.0, 42.0))
        self.assertEqual(self.app.state.bg_x, 67.0)
        self.assertEqual(self.app.state.bg_y, -42.0)


class WheelScrollingTests(UIBase):
    def _show_tab(self, index: int):
        self.app.notebook.select(index)
        self.root.update_idletasks()
        self.root.update()

    def _wheel(self, widget, delta: int = -120):
        before = tuple(self.app._right_scrolls["style"].canvas.yview())
        widget.event_generate("<MouseWheel>", delta=delta, when="now")
        self.root.update()
        return before

    def test_right_inspector_scrolls_after_switching_tabs_and_back(self):
        # style tab: wheel over a field inside its scrollable content
        self._show_tab(1)
        style_scroll = self.app._right_scrolls["style"]
        cv = style_scroll.canvas
        cv.yview_moveto(0.0); self.root.update()
        before = tuple(cv.yview())
        self.app._number_fields["font_song"].entry.event_generate("<MouseWheel>", delta=-120, when="now")
        self.root.update()
        after = tuple(cv.yview())
        self.assertGreater(after[0], before[0], "wheel down must scroll the style inspector")

        # prepress tab (it was inactive and unmapped during the first wheel event).
        # V26.1 bug: _hit()/_alive_frames() deleted every unmapped tab from the
        # router, so after the first tab switch the right panel could not scroll.
        self._show_tab(3)
        prep = self.app._right_scrolls["prepress"]
        pcv = prep.canvas
        pcv.yview_moveto(0.0); self.root.update()
        before = tuple(pcv.yview())
        self.app._number_fields["cut_dash_mm"].entry.event_generate("<MouseWheel>", delta=-120, when="now")
        self.root.update()
        after = tuple(pcv.yview())
        self.assertGreater(after[0], before[0], "prepress tab must still scroll after switching tabs")

        # switch back to style: it must still be registered and scrollable
        self._show_tab(1)
        cv.yview_moveto(0.0); self.root.update()
        before = tuple(cv.yview())
        self.app._number_fields["font_song"].entry.event_generate("<MouseWheel>", delta=-120, when="now")
        self.root.update()
        self.assertGreater(cv.yview()[0], before[0], "style tab must remain scrollable after switching away and back")

    def test_wheel_up_and_wheel_over_combobox_does_not_change_preset(self):
        self._show_tab(1)
        cv = self.app._right_scrolls["style"].canvas
        cv.yview_moveto(0.0); self.root.update()
        self.app._number_fields["font_song"].entry.event_generate("<MouseWheel>", delta=-120, when="now")
        self.root.update()
        down = tuple(cv.yview())
        self.app._number_fields["font_song"].entry.event_generate("<MouseWheel>", delta=120, when="now")
        self.root.update()
        self.assertLess(cv.yview()[0], down[0], "wheel up must scroll back")
        # choose a non-default preset first; wheel must scroll the inspector,
        # not cycle the combobox selection
        combo = self.app._preset_widgets["text"]["combo"]
        chosen = "SA90 · 二类带（High / 70μs）"
        self.app.v_text_preset.set(chosen)
        cv.yview_moveto(0.0); self.root.update()
        before = tuple(cv.yview())
        combo.event_generate("<MouseWheel>", delta=-120, when="now")
        self.root.update()
        self.assertGreater(cv.yview()[0], before[0])
        self.assertEqual(self.app.v_text_preset.get(), chosen)

    def test_wheel_outside_scroll_areas_does_not_scroll_inspector(self):
        self._show_tab(1)
        cv = self.app._right_scrolls["style"].canvas
        cv.yview_moveto(0.0); self.root.update()
        before = tuple(cv.yview())
        self.app.export_btn.event_generate("<MouseWheel>", delta=-120, when="now")
        self.root.update()
        self.assertEqual(tuple(cv.yview()), before)


from pathlib import Path  # noqa: E402  (used in test body above)

if __name__ == "__main__":
    unittest.main()
