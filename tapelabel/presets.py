# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Editable presets for bottom-right text and dashed cut lines.

Data lives in `<source-or-exe folder>/presets/presets.json`, so a preset is
shared by every run of the same folder, survives upgrades, and can be edited
or version-controlled by hand.  Writes are atomic and the file is human
readable/indented.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import os
import tempfile
import uuid
from pathlib import Path

from . import constants as C


class PresetError(Exception):
    """User-readable preset error."""


TEXT_FIELDS = ("font_right", "type1", "type2", "model")
CUT_NUMERIC_FIELDS = ("cut_dash_mm", "cut_gap_mm", "cut_width_mm")


def _now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def default_text_presets() -> list[dict]:
    return [
        {"id": "text-ef60-type1", "name": "EF60 · 一类带（模板默认）",
         "font_right": 4.0,
         "type1": "TYPE Ⅰ(NORMAL) POSITION",
         "type2": "NORMAL BIAS 120μs EQ",
         "model": "EF60"},
        {"id": "text-ef90-type1", "name": "EF90 · 一类带",
         "font_right": 4.0,
         "type1": "TYPE Ⅰ(NORMAL) POSITION",
         "type2": "NORMAL BIAS 120μs EQ",
         "model": "EF90"},
        {"id": "text-sa90-type2", "name": "SA90 · 二类带（High / 70μs）",
         "font_right": 4.0,
         "type1": "TYPE Ⅱ (HIGH) POSITION",
         "type2": "HIGH BIAS 70μs EQ",
         "model": "SA90"},
        {"id": "text-ma90-type4", "name": "MA90 · 四类带（Metal / 70μs）",
         "font_right": 4.0,
         "type1": "TYPE Ⅳ (METAL) POSITION",
         "type2": "METAL BIAS 70μs EQ",
         "model": "MA90"},
    ]


def default_cut_presets() -> list[dict]:
    return [
        {"id": "cut-ef60-template", "name": "EF60 模板默认（黑色细虚线）",
         "cut_enabled": True, "cut_dash_mm": C.DEFAULT_CUT_DASH_MM,
         "cut_gap_mm": C.DEFAULT_CUT_GAP_MM, "cut_width_mm": C.DEFAULT_CUT_WIDTH_MM,
         "cut_color": [0, 0, 0]},
        {"id": "cut-fine-light", "name": "细密点线 · 浅色底",
         "cut_enabled": True, "cut_dash_mm": 0.20, "cut_gap_mm": 0.08,
         "cut_width_mm": 0.12, "cut_color": [0, 0, 0]},
        {"id": "cut-white-dark", "name": "白色虚线 · 深色背景",
         "cut_enabled": True, "cut_dash_mm": 0.45, "cut_gap_mm": 0.20,
         "cut_width_mm": 0.20, "cut_color": [255, 255, 255]},
        {"id": "cut-coarse", "name": "粗长虚线 · 黑色",
         "cut_enabled": True, "cut_dash_mm": 0.70, "cut_gap_mm": 0.28,
         "cut_width_mm": 0.26, "cut_color": [0, 0, 0]},
        {"id": "cut-off", "name": "不显示切割线（净图）",
         "cut_enabled": False, "cut_dash_mm": C.DEFAULT_CUT_DASH_MM,
         "cut_gap_mm": C.DEFAULT_CUT_GAP_MM, "cut_width_mm": C.DEFAULT_CUT_WIDTH_MM,
         "cut_color": [0, 0, 0]},
    ]


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _color(value, default=(0, 0, 0)) -> list[int]:
    try:
        r, g, b = (int(round(float(x))) for x in value)
        return [max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))]
    except Exception:
        return list(default)


def normalize_text_preset(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    pid = str(raw.get("id") or "").strip() or ("text-" + uuid.uuid4().hex[:10])
    try:
        font_right = _clamp(float(raw.get("font_right", C.DEFAULT_FONT_RIGHT)),
                            C.MIN_FONT_RIGHT, C.MAX_FONT_RIGHT)
    except (TypeError, ValueError):
        font_right = C.DEFAULT_FONT_RIGHT
    entry = {
        "id": pid, "name": name[:80], "font_right": font_right,
        "type1": str(raw.get("type1") or "").replace("\r", " ").replace("\n", " "),
        "type2": str(raw.get("type2") or "").replace("\r", " ").replace("\n", " "),
        "model": str(raw.get("model") or "").replace("\r", " ").replace("\n", " "),
    }
    return entry


def normalize_cut_preset(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    pid = str(raw.get("id") or "").strip() or ("cut-" + uuid.uuid4().hex[:10])

    def num(key, default, lo, hi):
        try:
            return _clamp(float(raw.get(key, default)), lo, hi)
        except (TypeError, ValueError):
            return float(default)

    entry = {
        "id": pid, "name": name[:80],
        "cut_enabled": bool(raw.get("cut_enabled", True)),
        "cut_dash_mm": num("cut_dash_mm", C.DEFAULT_CUT_DASH_MM, C.MIN_CUT_DASH_MM, C.MAX_CUT_DASH_MM),
        "cut_gap_mm": num("cut_gap_mm", C.DEFAULT_CUT_GAP_MM, C.MIN_CUT_GAP_MM, C.MAX_CUT_GAP_MM),
        "cut_width_mm": num("cut_width_mm", C.DEFAULT_CUT_WIDTH_MM, C.MIN_CUT_WIDTH_MM, C.MAX_CUT_WIDTH_MM),
        "cut_color": _color(raw.get("cut_color", [0, 0, 0])),
    }
    return entry


def text_fields_from_state(state) -> dict:
    return {
        "font_right": float(state.font_right),
        "type1": str(state.type1),
        "type2": str(state.type2),
        "model": str(state.model),
    }


def cut_fields_from_state(state) -> dict:
    return {
        "cut_enabled": bool(state.cut_enabled),
        "cut_dash_mm": float(state.cut_dash_mm),
        "cut_gap_mm": float(state.cut_gap_mm),
        "cut_width_mm": float(state.cut_width_mm),
        "cut_color": [int(v) for v in state.cut_color],
    }


def _fields_equal(entry: dict, fields: dict, kind: str) -> bool:
    if kind == "text":
        try:
            return (abs(float(entry.get("font_right", -1)) - float(fields["font_right"])) < 1e-9
                    and str(entry.get("type1", "")) == str(fields["type1"])
                    and str(entry.get("type2", "")) == str(fields["type2"])
                    and str(entry.get("model", "")) == str(fields["model"]))
        except Exception:
            return False
    try:
        return (bool(entry.get("cut_enabled", True)) == bool(fields["cut_enabled"])
                and abs(float(entry.get("cut_dash_mm", -1)) - float(fields["cut_dash_mm"])) < 1e-9
                and abs(float(entry.get("cut_gap_mm", -1)) - float(fields["cut_gap_mm"])) < 1e-9
                and abs(float(entry.get("cut_width_mm", -1)) - float(fields["cut_width_mm"])) < 1e-9
                and list(entry.get("cut_color", [])) == list(fields["cut_color"]))
    except Exception:
        return False


class PresetStore:
    def __init__(self, path: str | os.PathLike | None = None):
        if path is None:
            try:
                path = C.presets_dir() / "presets.json"
            except OSError:
                # Very restricted install location: still start, use writable app data.
                path = C.app_data_dir() / "presets.json"
        self.path = Path(path)
        self.load_error: str | None = None
        self._bad_file = False
        self.text_presets: list[dict] = []
        self.cut_presets: list[dict] = []
        self.load()

    # ------------------------------------------------------------------ load/save
    def load(self) -> None:
        self.load_error = None
        self._bad_file = False
        if not self.path.exists():
            self.text_presets = default_text_presets()
            self.cut_presets = default_cut_presets()
            self._dedupe_ids()
            try:
                self.save()
            except PresetError as exc:
                self.load_error = f"无法创建预设文件：{exc}"
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("根节点不是对象")
            text_list = [normalize_text_preset(x) for x in raw.get("text_presets", [])]
            cut_list = [normalize_cut_preset(x) for x in raw.get("cut_presets", [])]
            self.text_presets = [x for x in text_list if x]
            self.cut_presets = [x for x in cut_list if x]
            self._dedupe_ids()
        except Exception as exc:
            self._bad_file = True
            self.load_error = f"预设文件无法读取（{exc}），本次已回退到内置预设。"
            self.text_presets = default_text_presets()
            self.cut_presets = default_cut_presets()
            self._dedupe_ids()

    def _dedupe_ids(self) -> None:
        seen: set[str] = set()
        for lst, prefix in ((self.text_presets, "text"), (self.cut_presets, "cut")):
            for entry in lst:
                pid = str(entry.get("id") or "")
                if not pid or pid in seen:
                    pid = f"{prefix}-{uuid.uuid4().hex[:10]}"
                    entry["id"] = pid
                seen.add(pid)

    def save(self) -> None:
        payload = {
            "version": 1,
            "description": "TapeLabelMaker presets — 可手动编辑；color 为 [R,G,B]；长度单位为 mm。",
            "updated_at": _now(),
            "text_presets": self.text_presets,
            "cut_presets": self.cut_presets,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if self._bad_file and self.path.exists():
                backup = self.path.with_name(self.path.name + ".invalid-backup")
                try:
                    if not backup.exists():
                        backup.write_bytes(self.path.read_bytes())
                except OSError:
                    pass
            fd, tmp = tempfile.mkstemp(prefix=self.path.name + ".", suffix=".tmp", dir=str(self.path.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    json.dump(payload, fh, ensure_ascii=False, indent=2)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
        except OSError as exc:
            raise PresetError(f"无法写入预设文件：{exc}") from exc
        self.load_error = None
        self._bad_file = False

    # ------------------------------------------------------------------ lookup
    def entries(self, kind: str) -> list[dict]:
        return self.text_presets if kind == "text" else self.cut_presets

    def find(self, kind: str, preset_id: str) -> dict | None:
        return next((x for x in self.entries(kind) if x.get("id") == preset_id), None)

    def find_by_name(self, kind: str, name: str) -> dict | None:
        return next((x for x in self.entries(kind) if x.get("name") == name), None)

    # ------------------------------------------------------------------ mutations
    def _check_name(self, kind: str, name: str, exclude_id: str | None = None) -> str:
        name = str(name or "").strip()
        if not name:
            raise PresetError("预设名称不能为空。")
        if len(name) > 80:
            name = name[:80]
        for entry in self.entries(kind):
            if entry.get("id") != exclude_id and entry.get("name", "").strip().lower() == name.lower():
                raise PresetError(f"已经有一个名为“{name}”的预设，请换一个名称。")
        return name

    def add(self, kind: str, name: str, fields: dict) -> dict:
        self._check_name(kind, name)
        if kind == "text":
            entry = normalize_text_preset({"id": "text-" + uuid.uuid4().hex[:10], "name": name, **fields})
            if entry is None:
                raise PresetError("预设内容不完整。")
            old = copy.deepcopy(self.text_presets)
            self.text_presets.append(entry)
        elif kind == "cut":
            entry = normalize_cut_preset({"id": "cut-" + uuid.uuid4().hex[:10], "name": name, **fields})
            if entry is None:
                raise PresetError("预设内容不完整。")
            old = copy.deepcopy(self.cut_presets)
            self.cut_presets.append(entry)
        else:
            raise PresetError("未知的预设类型。")
        try:
            self.save()
        except PresetError:
            if kind == "text":
                self.text_presets = old
            else:
                self.cut_presets = old
            raise
        return entry

    def update(self, kind: str, preset_id: str, name: str, fields: dict) -> dict:
        lst = self.entries(kind)
        pos = next((i for i, x in enumerate(lst) if x.get("id") == preset_id), -1)
        if pos < 0:
            raise PresetError("找不到所选的预设，可能文件已被外部修改。")
        clean = self._check_name(kind, name, exclude_id=preset_id)
        if kind == "text":
            entry = normalize_text_preset({"id": preset_id, "name": clean, **fields})
            old = copy.deepcopy(self.text_presets)
            self.text_presets[pos] = entry
        else:
            entry = normalize_cut_preset({"id": preset_id, "name": clean, **fields})
            old = copy.deepcopy(self.cut_presets)
            self.cut_presets[pos] = entry
        try:
            self.save()
        except PresetError:
            if kind == "text":
                self.text_presets = old
            else:
                self.cut_presets = old
            raise
        return entry

    def remove(self, kind: str, preset_id: str) -> None:
        lst = self.entries(kind)
        pos = next((i for i, x in enumerate(lst) if x.get("id") == preset_id), -1)
        if pos < 0:
            raise PresetError("找不到所选的预设。")
        old = copy.deepcopy(lst)
        del lst[pos]
        try:
            self.save()
        except PresetError:
            if kind == "text":
                self.text_presets = old
            else:
                self.cut_presets = old
            raise

    def fields_equal(self, kind: str, entry: dict, fields: dict) -> bool:
        return _fields_equal(entry, fields, kind)
