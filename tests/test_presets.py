# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
import json
import unittest

from tapelabel import constants as C
from tapelabel.presets import (PresetError, PresetStore, cut_fields_from_state,
                               default_cut_presets, default_text_presets,
                               text_fields_from_state)
from tapelabel.project import LabelState
from tests._tmp import make_tmpdir, drop_tmpdir


class PresetStoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = make_tmpdir("presets_")
        self.path = self.dir / "presets" / "presets.json"
        self.store = PresetStore(self.path)

    def tearDown(self):
        drop_tmpdir(self.dir)

    def test_missing_file_is_seeded_and_written(self):
        self.assertIsNone(self.store.load_error)
        self.assertTrue(self.path.is_file())
        self.assertGreaterEqual(len(self.store.text_presets), 4)
        self.assertGreaterEqual(len(self.store.cut_presets), 4)
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertEqual([p["model"] for p in raw["text_presets"][:3]], ["EF60", "EF90", "SA90"])
        self.assertEqual(raw["text_presets"][0]["type1"], "TYPE Ⅰ(NORMAL) POSITION")
        self.assertEqual(raw["cut_presets"][0]["cut_dash_mm"], C.DEFAULT_CUT_DASH_MM)
        self.assertTrue(any(p["cut_enabled"] is False for p in raw["cut_presets"]))

    def test_reload_from_disk(self):
        st = LabelState()
        st.font_right = 4.6; st.type1 = "TYPE Ⅱ (HIGH) POSITION"; st.type2 = "HIGH BIAS 70μs EQ"; st.model = "SA-X"
        entry = self.store.add_text if hasattr(self.store, "add_text") else None
        added = self.store.add("text", "我的二类带", text_fields_from_state(st))
        again = PresetStore(self.path)
        found = again.find("text", added["id"])
        self.assertIsNotNone(found)
        self.assertEqual(found["model"], "SA-X")
        self.assertEqual(found["font_right"], 4.6)
        self.assertEqual(found["type2"], "HIGH BIAS 70μs EQ")

    def test_duplicate_name_rejected(self):
        with self.assertRaises(PresetError) as cm:
            self.store.add("text", default_text_presets()[0]["name"], text_fields_from_state(LabelState()))
        self.assertIn("已经有一个名为", str(cm.exception))
        # case-insensitive
        with self.assertRaises(PresetError):
            self.store.add("cut", "ef60 模板默认（黑色细虚线）", cut_fields_from_state(LabelState()))

    def test_cut_preset_add_update_delete_persist(self):
        st = LabelState(); st.cut_enabled = True
        st.cut_dash_mm = 0.61; st.cut_gap_mm = 0.23; st.cut_width_mm = 0.24; st.cut_color = (12, 34, 56)
        e = self.store.add("cut", "我的长期刀模", cut_fields_from_state(st))
        self.assertEqual(e["cut_width_mm"], 0.24)
        self.assertEqual(e["cut_color"], [12, 34, 56])
        st.cut_dash_mm = 0.72
        e2 = self.store.update("cut", e["id"], e["name"], cut_fields_from_state(st))
        self.assertEqual(e2["cut_dash_mm"], 0.72)
        again = PresetStore(self.path)
        self.assertEqual(again.find("cut", e["id"])["cut_dash_mm"], 0.72)
        again.remove("cut", e["id"])
        self.assertIsNone(PresetStore(self.path).find("cut", e["id"]))

    def test_fields_equal_detects_changes(self):
        p = self.store.text_presets[0]
        st = LabelState()
        self.assertTrue(self.store.fields_equal("text", p, text_fields_from_state(st)))
        st.model = "EF90"
        self.assertFalse(self.store.fields_equal("text", p, text_fields_from_state(st)))
        cp = self.store.cut_presets[2]
        st2 = LabelState(); st2.cut_dash_mm = cp["cut_dash_mm"]; st2.cut_gap_mm = cp["cut_gap_mm"]
        st2.cut_width_mm = cp["cut_width_mm"]; st2.cut_color = tuple(cp["cut_color"]); st2.cut_enabled = True
        self.assertTrue(self.store.fields_equal("cut", cp, cut_fields_from_state(st2)))
        st2.cut_color = (0, 0, 0)
        self.assertFalse(self.store.fields_equal("cut", cp, cut_fields_from_state(st2)))

    def test_valid_empty_store_stays_empty_on_reload(self):
        for p in list(self.store.text_presets):
            self.store.remove("text", p["id"])
        again = PresetStore(self.path)
        self.assertEqual(again.text_presets, [])
        self.assertGreater(len(again.cut_presets), 0)  # other kind untouched

    def test_corrupt_file_falls_back_and_is_backed_up_on_next_save(self):
        bad = self.dir / "bad.json"
        bad.write_text("{ not valid json", encoding="utf-8")
        store = PresetStore(bad)
        self.assertIsNotNone(store.load_error)
        self.assertIn("回退", store.load_error)
        self.assertEqual(len(store.text_presets), len(default_text_presets()))
        store.add("text", "写入新预设", text_fields_from_state(LabelState()))
        self.assertIsNone(store.load_error)
        self.assertTrue((bad.parent / (bad.name + ".invalid-backup")).is_file())
        fresh = PresetStore(bad)
        self.assertIsNone(fresh.load_error)
        self.assertTrue(any(p["name"] == "写入新预设" for p in fresh.text_presets))

    def test_normalization_of_bad_values(self):
        st = LabelState()
        fields = text_fields_from_state(st)
        fields["font_right"] = 9999  # clamped to max
        e = self.store.add("text", "clamp test", fields)
        self.assertEqual(e["font_right"], C.MAX_FONT_RIGHT)
        cut = cut_fields_from_state(st)
        cut["cut_dash_mm"] = 0.0001; cut["cut_color"] = [999, -5, "x"]
        c = self.store.add("cut", "clamp cut", cut)
        self.assertEqual(c["cut_dash_mm"], C.MIN_CUT_DASH_MM)
        self.assertEqual(c["cut_color"], [0, 0, 0])


if __name__ == "__main__":
    unittest.main()
