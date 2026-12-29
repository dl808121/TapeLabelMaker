# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""模板规格与产品常量。

几何数据来自 EF60 标签模板（PSDT 源文件，600 PPI）：
- 画布 2173 × 992 px，ResolutionInfo = 600 PPI → 物理尺寸 92.0 × 42.0 mm
- 外框路径 (1.0, 1.0) → (91.0, 41.0) mm，圆角 R1
- 开孔路径 (11.0, 17.1) → (81.0, 32.4) mm（70 × 15.3 mm），圆角 R1
- 4 个文字图层全部是 Microsoft YaHei UI Bold：
  面字母 14 pt、歌名 5 pt、右下小字 4 pt、型号 10 pt（= 小字 × 2.5）
- 虚线为黑色，600 PPI 下实测约 7.25 px 实线 + 2.4 px 间隔、4 px 线宽
- 模板为纯白底、黑色文字，默认文案见下方 DEFAULT_* 常量

本版本把输出分辨率对齐到模板的 600 DPI（V25 是 300 DPI），所以输出像素与模板同尺寸，
文字字号仍使用相同的 pt 值，物理尺寸保持不变。
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

APP_NAME = "磁带标签生成器"
APP_VERSION = "2.1.2"
PROJECT_FORMAT = "TapeLabelMakerProject"
PROJECT_FORMAT_VERSION = 3
PROJECT_EXTENSION = ".tapelabel.json"

# ---------------- template geometry at 600 DPI ----------------
DPI = 600
MM_TO_PX = DPI / 25.4
CW, CH = round(92 * MM_TO_PX), round(42 * MM_TO_PX)          # 2173 × 992
OUT_X = OUT_Y = round(1 * MM_TO_PX)                          # 24
OUT_W, OUT_H = round(90 * MM_TO_PX), round(40 * MM_TO_PX)    # 2126 × 945
RADIUS = round(1 * MM_TO_PX)                                 # 24
HOLE_X, HOLE_Y = round(11 * MM_TO_PX), round(17.1 * MM_TO_PX)  # 260, 404
HOLE_W, HOLE_H = round(70 * MM_TO_PX), round(15.3 * MM_TO_PX)  # 1654, 361

MODEL_RATIO = 2.5
INFO_MARGIN_MM = 1.5
INFO_GAP_MM = 0.8

# Typography (pt) — identical to the PSDT text layers
DEFAULT_FONT_SIDE = 14.0
DEFAULT_FONT_SONG = 5.0
DEFAULT_FONT_RIGHT = 4.0
MIN_SONG_PT = 3.0
MIN_INFO_PT = 2.4
MIN_SIDE_PT = 4.0
MAX_FONT_SIDE = 120.0
MIN_FONT_SIDE = 4.0
MIN_FONT_SONG = 1.0
MAX_FONT_SONG = 48.0
MIN_FONT_RIGHT = 1.0
MAX_FONT_RIGHT = 24.0

# Default copy from the template
DEFAULT_SIDE_A = "A"
DEFAULT_SIDE_B = "B"
DEFAULT_TYPE1 = "TYPE Ⅰ(NORMAL) POSITION"
DEFAULT_TYPE2 = "NORMAL BIAS 120μs EQ"
DEFAULT_MODEL = "EF60"
SONG_SEP = " · "

# Template look: white paper, black ink, black dashed cut lines
PAPER_WHITE = (255, 255, 255)
INK_BLACK = (0, 0, 0)

# Dashed stroke measured from the flattened PSDT at 600 PPI.
# Both rectangles use the same 0.4-unit PSD stroke that rasterises to 4 px here.
CUT_WIDTH_PX = 4
DEFAULT_CUT_DASH_MM = 0.31
DEFAULT_CUT_GAP_MM = 0.10
DEFAULT_CUT_WIDTH_MM = 0.17  # 4 px at 600 DPI = 0.1693 mm
MIN_CUT_DASH_MM, MAX_CUT_DASH_MM = 0.05, 3.0
MIN_CUT_GAP_MM, MAX_CUT_GAP_MM = 0.03, 2.0
MIN_CUT_WIDTH_MM, MAX_CUT_WIDTH_MM = 0.05, 1.0

# Text safety box inside the top strip of the label
SONG_PAD_X_MM = 2.0
SONG_PAD_Y_MM = 1.5
SIDE_PAD_MM = 0.8

# Background fit modes
FIT_MODES = ("width", "contain", "cover")
FIT_LABELS = {"width": "适合宽度", "contain": "完整显示", "cover": "填满裁切"}

# Background adjustment ranges
# BG_LIMIT_MM is only the initial/fallback UI range when there is no readable
# background. With an image loaded, X/Y bounds are computed from the rendered
# image size: the maximum offset is where the image just clears the canvas.
BG_LIMIT_MM = 20.0
BG_ZOOM_MIN, BG_ZOOM_MAX = 20.0, 400.0
BG_GLOSS_MIN, BG_GLOSS_MAX = 0.0, 100.0

DEFAULT_SONGS_PER_SIDE = 6

# Files
def app_data_dir() -> Path:
    """Per-user writable data directory (cover cache, recovery, etc.)."""
    candidates: list[Path] = []
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if base:
        candidates.append(Path(base) / "TapeLabelMaker")
    candidates.append(Path.home() / ".tapelabelmaker")
    candidates.append(Path(tempfile.gettempdir()) / "TapeLabelMaker")
    # Last resort for restricted/sandboxed runs where AppData is not writable.
    candidates.append(Path.cwd() / ".tapelabel_cache")
    last_error: Exception | None = None
    for p in candidates:
        try:
            p.mkdir(parents=True, exist_ok=True)
            # verify it is actually writable, not only existing
            probe = p / f".write_test_{os.getpid()}"
            probe.write_bytes(b"ok")
            probe.unlink(missing_ok=True)
            return p
        except OSError as exc:
            last_error = exc
            continue
    raise OSError(f"无法创建应用数据目录：{last_error}")


def cover_cache_dir() -> Path:
    p = app_data_dir() / "covers"
    p.mkdir(parents=True, exist_ok=True)
    return p


def app_base_dir() -> Path:
    """Folder that owns editable user data (presets, etc.).

    Running from source it is the project/source folder; running the packaged
    app it is the folder that contains the exe (not PyInstaller's temp
    `_internal`/`_MEIPASS`).  This is exactly where the user asked presets to
    live so they survive upgrades and can be edited in a text editor.
    """
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def presets_dir() -> Path:
    override = os.environ.get("TAPELABEL_PRESET_DIR")
    if override:
        p = Path(override)
    else:
        p = app_base_dir() / "presets"
    p.mkdir(parents=True, exist_ok=True)
    return p


# PSDT facts kept here so the UI can show the spec and tests can assert against it.
TEMPLATE_SPEC = {
    "file": "EF60标签模板.psdt",
    "pixels": (CW, CH),
    "dpi": DPI,
    "bleed_mm": (92.0, 42.0),
    "trim_mm": (90.0, 40.0),
    "hole_mm": (70.0, 15.3),
    "hole_xy_mm": (11.0, 17.1),
    "radius_mm": 1.0,
    "font": "Microsoft YaHei UI Bold",
    "font_sizes_pt": {"side": 14.0, "song": 5.0, "small": 4.0, "model": 10.0},
    "cut_color": INK_BLACK,
    "cut_width_px": CUT_WIDTH_PX,
    "cut_width_mm": DEFAULT_CUT_WIDTH_MM,
    "cut_dash_mm": DEFAULT_CUT_DASH_MM,
    "cut_gap_mm": DEFAULT_CUT_GAP_MM,
}
