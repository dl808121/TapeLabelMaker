# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Editable project state + project file (save / open) helpers."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from . import constants as C


class ProjectError(Exception):
    """User-readable project file error."""


def _as_float(value: Any, default: float) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if f != f or f in (float("inf"), float("-inf")):
        return default
    return f


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_color(value: Any, default: tuple[int, int, int]) -> tuple[int, int, int]:
    try:
        r, g, b = (int(round(float(v))) for v in value)
        return (max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b)))
    except Exception:
        return default


@dataclass
class LabelState:
    """All persistent state of one label project.

    A snapshot from :meth:`to_dict` is a plain JSON-safe dict and is used both
    for undo/redo and for saving projects.
    """

    songs_a: list[str] = field(default_factory=lambda: [""] * C.DEFAULT_SONGS_PER_SIDE)
    songs_b: list[str] = field(default_factory=lambda: [""] * C.DEFAULT_SONGS_PER_SIDE)
    side_a: str = C.DEFAULT_SIDE_A
    side_b: str = C.DEFAULT_SIDE_B
    font_side: float = C.DEFAULT_FONT_SIDE
    font_song: float = C.DEFAULT_FONT_SONG
    font_right: float = C.DEFAULT_FONT_RIGHT
    type1: str = C.DEFAULT_TYPE1
    type2: str = C.DEFAULT_TYPE2
    model: str = C.DEFAULT_MODEL
    text_color: tuple[int, int, int] = C.INK_BLACK
    cut_color: tuple[int, int, int] = C.INK_BLACK
    bg_path: str | None = None
    bg_x: float = 0.0
    bg_y: float = 0.0
    bg_zoom: float = 100.0
    bg_gloss: float = 0.0
    bg_fit: str = "width"
    cut_enabled: bool = True
    cut_dash_mm: float = C.DEFAULT_CUT_DASH_MM
    cut_gap_mm: float = C.DEFAULT_CUT_GAP_MM
    cut_width_mm: float = C.DEFAULT_CUT_WIDTH_MM

    # ---- convenience ----
    def songs_for(self, side: str) -> list[str]:
        return self.songs_a if side == "A" else self.songs_b

    def set_songs(self, side: str, values: list[str]) -> None:
        if side == "A":
            self.songs_a = list(values)
        else:
            self.songs_b = list(values)

    def side_letter(self, side: str) -> str:
        return self.side_a if side == "A" else self.side_b

    def copy(self) -> "LabelState":
        return LabelState.from_dict(self.to_dict())

    # ---- serialisation ----
    def to_dict(self) -> dict:
        return {
            "songs_a": [str(s) for s in self.songs_a],
            "songs_b": [str(s) for s in self.songs_b],
            "side_a": str(self.side_a),
            "side_b": str(self.side_b),
            "font_side": float(self.font_side),
            "font_song": float(self.font_song),
            "font_right": float(self.font_right),
            "type1": str(self.type1),
            "type2": str(self.type2),
            "model": str(self.model),
            "text_color": [int(v) for v in self.text_color],
            "cut_color": [int(v) for v in self.cut_color],
            "bg_path": self.bg_path,
            "bg_x": float(self.bg_x),
            "bg_y": float(self.bg_y),
            "bg_zoom": float(self.bg_zoom),
            "bg_gloss": float(self.bg_gloss),
            "bg_fit": str(self.bg_fit),
            "cut_enabled": bool(self.cut_enabled),
            "cut_dash_mm": float(self.cut_dash_mm),
            "cut_gap_mm": float(self.cut_gap_mm),
            "cut_width_mm": float(self.cut_width_mm),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "LabelState":
        if not isinstance(data, dict):
            raise ProjectError("工程数据格式不正确（应为 JSON 对象）。")
        d = cls()  # defaults for missing fields (forward/backward compatible)

        def string_list(v: Any) -> list[str]:
            if isinstance(v, list):
                return [str(x) for x in v]
            return []

        if "songs_a" in data:
            d.songs_a = string_list(data.get("songs_a"))
        if "songs_b" in data:
            d.songs_b = string_list(data.get("songs_b"))
        if not d.songs_a and not d.songs_b:
            # An intentionally empty playlist is valid; leave it empty.
            pass
        for key in ("side_a", "side_b", "type1", "type2", "model"):
            if key in data and data[key] is not None:
                setattr(d, key, str(data[key]))
        for key, default in (
            ("font_side", C.DEFAULT_FONT_SIDE), ("font_song", C.DEFAULT_FONT_SONG),
            ("font_right", C.DEFAULT_FONT_RIGHT), ("bg_x", 0.0), ("bg_y", 0.0),
            ("bg_zoom", 100.0), ("bg_gloss", 0.0),
            ("cut_dash_mm", C.DEFAULT_CUT_DASH_MM), ("cut_gap_mm", C.DEFAULT_CUT_GAP_MM),
            ("cut_width_mm", C.DEFAULT_CUT_WIDTH_MM),
        ):
            if key in data:
                setattr(d, key, _as_float(data[key], default))
        if "text_color" in data:
            d.text_color = _as_color(data["text_color"], C.INK_BLACK)
        if "cut_color" in data:
            d.cut_color = _as_color(data["cut_color"], C.INK_BLACK)
        bg = data.get("bg_path")
        d.bg_path = str(bg) if bg else None
        fit = str(data.get("bg_fit", "width"))
        d.bg_fit = fit if fit in C.FIT_MODES else "width"
        d.cut_enabled = bool(data.get("cut_enabled", True))
        # clamp only to hard physical limits; keep user values where possible
        d.font_side = min(max(d.font_side, C.MIN_FONT_SIDE), C.MAX_FONT_SIDE)
        d.font_song = min(max(d.font_song, C.MIN_FONT_SONG), C.MAX_FONT_SONG)
        d.font_right = min(max(d.font_right, C.MIN_FONT_RIGHT), C.MAX_FONT_RIGHT)
        # X/Y offsets are validated in the UI against the current image,
        # fit mode and zoom (maximum = image just fully leaves the canvas).
        # Do not clamp saved projects to the old fixed ±20 mm range.
        d.bg_zoom = min(max(d.bg_zoom, C.BG_ZOOM_MIN), C.BG_ZOOM_MAX)
        d.bg_gloss = min(max(d.bg_gloss, C.BG_GLOSS_MIN), C.BG_GLOSS_MAX)
        d.cut_dash_mm = min(max(d.cut_dash_mm, C.MIN_CUT_DASH_MM), C.MAX_CUT_DASH_MM)
        d.cut_gap_mm = min(max(d.cut_gap_mm, C.MIN_CUT_GAP_MM), C.MAX_CUT_GAP_MM)
        d.cut_width_mm = min(max(d.cut_width_mm, C.MIN_CUT_WIDTH_MM), C.MAX_CUT_WIDTH_MM)
        return d


# ----------------------------------------------------------------------------
# Persistence
# ----------------------------------------------------------------------------

def _asset_name(source: str) -> str:
    suffix = Path(source).suffix.lower()
    if suffix not in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
        suffix = ".png"
    return "background" + suffix


def _copy_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=dst.name + ".", suffix=".tmp", dir=str(dst.parent))
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def save_project_file(path: str | os.PathLike, state: LabelState) -> list[str]:
    """Write a self-contained project. Returns non-fatal warnings.

    The background image is copied next to the project in `<stem>_assets/`
    and referenced relatively, so moving the folder keeps the project usable.
    """
    target = Path(path)
    if target.suffix.lower() != ".json":
        target = target.with_name(target.name + C.PROJECT_EXTENSION)
    target = target.resolve()
    parent = target.parent
    warnings: list[str] = []
    data = state.to_dict()
    bg_path = data.pop("bg_path", None)
    bg_rel = None
    if bg_path:
        src = Path(bg_path)
        if src.is_file():
            stem = target.name
            if stem.lower().endswith(C.PROJECT_EXTENSION):
                stem = stem[: -len(C.PROJECT_EXTENSION)]
            else:
                stem = target.stem
            assets = parent / (stem + "_assets")
            dst = assets / _asset_name(str(src))
            try:
                if not dst.exists() or dst.stat().st_size != src.stat().st_size or dst.read_bytes() != src.read_bytes():
                    _copy_atomic(src, dst)
                bg_rel = dst.relative_to(parent).as_posix()
            except OSError as exc:
                warnings.append(f"背景图复制失败，工程将不包含背景：{exc}")
        else:
            warnings.append("原背景图文件已不存在，工程将不包含背景。")
    payload = {
        "format": C.PROJECT_FORMAT,
        "version": C.PROJECT_FORMAT_VERSION,
        "app_version": C.APP_VERSION,
        "state": data,
        "background": bg_rel,
    }
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=str(parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
    except OSError as exc:
        raise ProjectError(f"无法保存工程：{exc}") from exc
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return warnings


def load_project_file(path: str | os.PathLike) -> LabelState:
    target = Path(path)
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProjectError(f"无法读取工程文件：{exc}") from exc
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ProjectError(f"工程文件不是有效的 JSON：{exc}") from exc
    if not isinstance(payload, dict) or payload.get("format") != C.PROJECT_FORMAT:
        raise ProjectError("这不是磁带标签生成器的工程文件。")
    version = payload.get("version", 0)
    try:
        version = int(version)
    except (TypeError, ValueError):
        version = 0
    if version > C.PROJECT_FORMAT_VERSION:
        raise ProjectError(f"工程版本 {version} 高于本软件支持的版本 {C.PROJECT_FORMAT_VERSION}，请升级软件。")
    data = payload.get("state")
    if not isinstance(data, dict):
        raise ProjectError("工程文件缺少 state 数据。")
    state = LabelState.from_dict(data)
    bg = payload.get("background")
    if bg:
        try:
            state.bg_path = str((target.parent / Path(str(bg))).resolve())
        except Exception:
            state.bg_path = None
    elif not data.get("bg_path"):
        state.bg_path = None
    return state


def project_name_from_path(path: str | os.PathLike | None) -> str:
    if not path:
        return "未命名标签"
    name = Path(path).name
    for suffix in (C.PROJECT_EXTENSION, ".json"):
        if name.lower().endswith(suffix):
            return name[: -len(suffix)]
    return Path(path).stem
