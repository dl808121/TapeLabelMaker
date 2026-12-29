# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
import json
import unittest
from pathlib import Path

from PIL import Image

from tapelabel import constants as C
from tapelabel.history import Timeline
from tapelabel.project import (LabelState, ProjectError, load_project_file,
                               save_project_file)
from tests._tmp import make_tmpdir, drop_tmpdir


class HistoryTests(unittest.TestCase):
    def test_initial_state_is_always_undoable(self):
        tl = Timeline({"x": 0})
        self.assertFalse(tl.can_undo)
        self.assertTrue(tl.commit({"x": 1}))
        self.assertTrue(tl.can_undo)
        self.assertEqual(tl.undo(), {"x": 0})
        self.assertFalse(tl.can_undo)
        self.assertTrue(tl.can_redo)
        self.assertEqual(tl.redo(), {"x": 1})

    def test_new_change_after_undo_discards_redo_branch(self):
        tl = Timeline({"x": 0})
        tl.commit({"x": 1}); tl.commit({"x": 2})
        self.assertEqual(tl.undo(), {"x": 1})
        self.assertTrue(tl.commit({"x": 9}))
        self.assertFalse(tl.can_redo)
        self.assertEqual(tl.entries[tl.index], {"x": 9})
        self.assertEqual(tl.undo(), {"x": 1})

    def test_commit_same_state_is_noop(self):
        tl = Timeline({"x": 0})
        self.assertFalse(tl.commit({"x": 0}))
        self.assertEqual(len(tl.entries), 1)

    def test_limit_keeps_latest_entries(self):
        tl = Timeline({"n": 0}, limit=3)
        for i in range(1, 6):
            tl.commit({"n": i})
        self.assertLessEqual(len(tl.entries), 3)
        self.assertEqual(tl.entries[tl.index], {"n": 5})
        self.assertEqual(tl.undo(), {"n": 4})


class StateTests(unittest.TestCase):
    def test_defaults(self):
        st = LabelState()
        self.assertEqual(len(st.songs_a), 6)
        self.assertEqual(len(st.songs_b), 6)
        self.assertTrue(all(s == "" for s in st.songs_a + st.songs_b))
        self.assertEqual(st.text_color, (0, 0, 0))
        self.assertEqual(st.cut_color, (0, 0, 0))
        self.assertEqual(st.bg_fit, "width")
        self.assertIsNone(st.bg_path)

    def test_snapshot_roundtrip(self):
        st = LabelState()
        st.songs_a = ["Song A", "Song B"]; st.songs_b = []
        st.side_a = "A"; st.side_b = "B"; st.font_song = 4.5
        st.type1 = "LINE 1"; st.model = "EF60"; st.text_color = (250, 250, 250)
        st.bg_fit = "cover"; st.bg_zoom = 123; st.cut_enabled = False
        st.cut_dash_mm = 0.4; st.cut_gap_mm = 0.12
        snap = st.to_dict()
        again = LabelState.from_dict(snap)
        self.assertEqual(again.to_dict(), snap)
        self.assertEqual(again.songs_b, [])
        # snapshots are independent of later mutations
        snap2 = again.to_dict(); again.songs_a.append("X")
        self.assertEqual(snap, snap2)

    def test_large_background_offsets_are_not_clamped_to_old_20mm_limit(self):
        # V26.1.1 and earlier clamped bg_x/bg_y to ±20 mm. Offsets are now
        # validated dynamically against the scaled image (max = just off canvas),
        # so project/state round-trips must preserve 80 mm etc.
        d = LabelState().to_dict()
        d["bg_path"] = "some-photo.png"
        d["bg_x"] = 80.0
        d["bg_y"] = -45.5
        again = LabelState.from_dict(d)
        self.assertEqual(again.bg_x, 80.0)
        self.assertEqual(again.bg_y, -45.5)
        self.assertEqual(LabelState.from_dict(again.to_dict()).bg_x, 80.0)

    def test_missing_fields_use_defaults_and_bad_values_do_not_crash(self):
        st = LabelState.from_dict({"songs_a": ["a"], "font_song": "oops", "bg_fit": "strange",
                                   "text_color": [300, -4, "x"]})
        self.assertEqual(st.songs_a, ["a"])
        self.assertEqual(st.font_song, C.DEFAULT_FONT_SONG)
        self.assertEqual(st.bg_fit, "width")
        self.assertEqual(st.text_color, C.INK_BLACK)  # invalid channel -> fallback colour
        self.assertEqual(st.songs_b, [""] * 6)
        with self.assertRaises(ProjectError):
            LabelState.from_dict([])


class ProjectFileTests(unittest.TestCase):
    def setUp(self):
        self.dir = make_tmpdir("project_")
        self.bg = self.dir / "photo.png"
        Image.new("RGB", (40, 30), (12, 200, 30)).save(self.bg)

    def tearDown(self):
        drop_tmpdir(self.dir)

    def test_save_and_load_roundtrip_with_background_asset(self):
        st = LabelState()
        st.songs_a = ["A song"]; st.songs_b = ["B song"]
        st.bg_path = str(self.bg); st.bg_zoom = 150; st.bg_fit = "contain"
        st.text_color = (238, 238, 238)
        target = self.dir / "demo.tapelabel.json"
        warnings = save_project_file(target, st)
        self.assertEqual(warnings, [])
        self.assertTrue(target.is_file())
        payload = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(payload["format"], C.PROJECT_FORMAT)
        self.assertEqual(payload["version"], C.PROJECT_FORMAT_VERSION)
        self.assertTrue(payload["background"].endswith("background.png"))
        self.assertTrue((self.dir / payload["background"]).is_file())
        # JSON must not retain a machine-specific absolute background path
        self.assertNotIn("bg_path", payload["state"])
        loaded = load_project_file(target)
        self.assertEqual(loaded.songs_a, ["A song"])
        self.assertEqual(loaded.bg_zoom, 150)
        self.assertEqual(loaded.text_color, (238, 238, 238))
        self.assertNotEqual(Path(loaded.bg_path), self.bg)
        self.assertTrue(Path(loaded.bg_path).is_file())
        self.assertEqual(Path(loaded.bg_path).parent.name, "demo_assets")

    def test_move_project_folder_keeps_asset_referenced_relatively(self):
        st = LabelState(); st.bg_path = str(self.bg)
        target = self.dir / "portable.tapelabel.json"
        save_project_file(target, st)
        moved = self.dir / "moved"; moved.mkdir()
        import shutil
        shutil.move(str(target), str(moved / target.name))
        shutil.move(str(self.dir / "portable_assets"), str(moved / "portable_assets"))
        loaded = load_project_file(moved / target.name)
        self.assertTrue(Path(loaded.bg_path).is_file())

    def test_save_with_missing_background_warns_and_loads(self):
        st = LabelState(); st.bg_path = str(self.dir / "nope.png")
        target = self.dir / "missing.tapelabel.json"
        warnings = save_project_file(target, st)
        self.assertTrue(warnings)
        loaded = load_project_file(target)
        self.assertIsNone(loaded.bg_path)

    def test_invalid_files_raise_user_readable_errors(self):
        p = self.dir / "bad.tapelabel.json"
        p.write_text("not json", encoding="utf-8")
        with self.assertRaises(ProjectError) as cm:
            load_project_file(p)
        self.assertIn("JSON", str(cm.exception))
        p.write_text(json.dumps({"format": "something-else"}), encoding="utf-8")
        with self.assertRaises(ProjectError):
            load_project_file(p)
        p.write_text(json.dumps({"format": C.PROJECT_FORMAT, "version": 999, "state": {}}), encoding="utf-8")
        with self.assertRaises(ProjectError) as cm:
            load_project_file(p)
        self.assertIn("版本", str(cm.exception))

    def test_save_adds_default_extension_when_missing(self):
        st = LabelState()
        returned = save_project_file(self.dir / "noext", st)
        self.assertEqual(returned, [])
        self.assertTrue((self.dir / "noext.tapelabel.json").is_file())


if __name__ == "__main__":
    unittest.main()
