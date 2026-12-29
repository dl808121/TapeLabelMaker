# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Colour-managed, all-or-nothing export for label artwork."""
from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageCms

from . import constants as C


class ExportError(Exception):
    """User-readable export error."""


FORMATS: dict[str, dict] = {
    "png": {"label": "PNG（无损）", "ext": ".png", "pil": "PNG", "modes": ("rgb",)},
    "jpg": {"label": "JPEG（高质量）", "ext": ".jpg", "pil": "JPEG", "modes": ("rgb", "cmyk")},
    "tiff": {"label": "TIFF（无损）", "ext": ".tiff", "pil": "TIFF", "modes": ("rgb", "cmyk")},
}
COLOR_MODES = {"rgb": "RGB（sRGB，屏幕/通用）", "cmyk": "CMYK（使用系统印刷 ICC）"}

_srgb_bytes_cache: bytes | None = None
_srgb_profile_cache = None


def srgb_profile_bytes() -> bytes:
    global _srgb_bytes_cache, _srgb_profile_cache
    if _srgb_bytes_cache is None:
        p = ImageCms.createProfile("sRGB")
        prof = ImageCms.ImageCmsProfile(p)
        _srgb_profile_cache = prof
        _srgb_bytes_cache = prof.tobytes()
    return _srgb_bytes_cache


def find_cmyk_profile() -> str | None:
    """Find a real CMYK output profile installed on this Windows machine.

    We intentionally do not bundle a third-party profile.  RSWOP.icm (U.S. Web
    Coated SWOP) ships with many Windows installations; other common press
    profiles placed in the system colour folder are also picked up.
    """
    candidates: list[str] = []
    env = os.environ.get("TAPELABEL_CMYK_PROFILE")
    if env:
        candidates.append(env)
    color_dir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "spool" / "drivers" / "color"
    names = (
        "RSWOP.icm", "USWebCoatedSWOP.icc", "USWebCoatedSWOP.icm",
        "CoatedFOGRA39.icc", "ISOcoated_v2_300_eci.icc", "ISOcoated_v2_eci.icc",
        "JapanColor2001Coated.icc",
    )
    for d in (color_dir,):
        for name in names:
            candidates.append(str(d / name))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def cmyk_profile_bytes(profile_path: str | None = None) -> bytes:
    p = profile_path or find_cmyk_profile()
    if not p:
        raise ExportError("未找到可用的 CMYK 印刷 ICC 配置文件。请安装印刷 ICC，或改用 RGB 导出。")
    try:
        return ImageCms.getOpenProfile(p).tobytes()
    except Exception as exc:
        raise ExportError(f"CMYK ICC 配置文件无法读取：{exc}") from exc


def convert_for_export(image: Image.Image, color_mode: str) -> tuple[Image.Image, bytes]:
    """Return (image in target mode, ICC bytes to embed)."""
    color_mode = color_mode.lower()
    if color_mode == "rgb":
        return image.convert("RGB"), srgb_profile_bytes()
    if color_mode == "cmyk":
        profile_path = find_cmyk_profile()
        if not profile_path:
            raise ExportError("未找到可用的 CMYK 印刷 ICC 配置文件。请安装印刷 ICC，或改用 RGB 导出。")
        try:
            src = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
            dst = ImageCms.getOpenProfile(profile_path)
            transform = ImageCms.buildTransformFromOpenProfiles(
                src, dst, "RGB", "CMYK",
                renderingIntent=ImageCms.Intent.PERCEPTUAL,
                flags=ImageCms.Flags.BLACKPOINTCOMPENSATION,
            )
            out = ImageCms.applyTransform(image.convert("RGB"), transform)
            return out, dst.tobytes()
        except ExportError:
            raise
        except Exception as exc:
            raise ExportError(f"CMYK 色彩转换失败：{exc}") from exc
    raise ExportError(f"不支持的色彩模式：{color_mode}")


def _save_one(image: Image.Image, path: Path, fmt: str, icc: bytes) -> None:
    info = FORMATS[fmt]
    kwargs = {"icc_profile": icc, "dpi": (C.DPI, C.DPI)}
    if fmt == "png":
        kwargs.update(optimize=False, compress_level=6)
    elif fmt == "jpg":
        kwargs.update(quality=96, subsampling=0, optimize=True)
    elif fmt == "tiff":
        kwargs.update(compression="tiff_lzw")
    image.save(path, info["pil"], **kwargs)


@dataclass
class ExportTarget:
    side: str          # "A" | "B"
    path: str


def export_images(images: dict[str, Image.Image], targets: list[ExportTarget],
                  fmt: str, color_mode: str) -> list[str]:
    """Export one or more sides atomically (best effort across files).

    - validates format/mode before touching user files
    - converts all images in memory first
    - writes each to a temp file in the destination folder
    - moves old files to backups, then replaces all; on failure restores old files
    - removes temp files and returns the written paths
    """
    fmt = fmt.lower()
    color_mode = color_mode.lower()
    if fmt not in FORMATS:
        raise ExportError(f"不支持的导出格式：{fmt}")
    if color_mode not in FORMATS[fmt]["modes"]:
        if fmt == "png" and color_mode == "cmyk":
            raise ExportError("PNG 不支持 CMYK。请改用 TIFF/JPEG，或选择 RGB。")
        raise ExportError(f"{FORMATS[fmt]['label']} 不支持 {color_mode.upper()} 模式。")
    if not targets:
        raise ExportError("没有选择要导出的面。")

    prepared: list[tuple[Image.Image, bytes]] = []
    for side in (t.side for t in targets):
        if side not in images:
            raise ExportError(f"缺少 {side} 面的渲染结果。")
        prepared.append(convert_for_export(images[side], color_mode))

    temps: list[Path] = []
    backups: list[tuple[Path, Path]] = []
    placed: list[Path] = []
    try:
        # 1) stage every file first: if encoding / permission fails nothing final changes
        for (img, icc), target in zip(prepared, targets):
            dest = Path(target.path)
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=dest.name + ".", suffix=".tmp", dir=str(dest.parent))
            os.close(fd)
            tmp_p = Path(tmp)
            temps.append(tmp_p)
            _save_one(img.convert(img.mode), tmp_p, fmt, icc)
            # sanity check: reopen the staged output
            with Image.open(tmp_p) as check:
                check.verify()
        # 2) back up existing files, then replace
        for (img, _icc), target in zip(prepared, targets):
            dest = Path(target.path)
            if dest.exists():
                fd, bak = tempfile.mkstemp(prefix=dest.name + ".", suffix=".bak", dir=str(dest.parent))
                os.close(fd)
                os.remove(bak)
                os.replace(dest, bak)
                backups.append((dest, Path(bak)))
        for tmp_p, target in zip(temps, targets):
            dest = Path(target.path)
            os.replace(tmp_p, dest)
            placed.append(dest)
        for _dest, bak in backups:
            try:
                os.remove(bak)
            except OSError:
                pass
        return [str(Path(t.path)) for t in targets]
    except ExportError:
        raise
    except Exception as exc:
        for dest in reversed(placed):
            try:
                if dest.exists():
                    os.remove(dest)
            except OSError:
                pass
        for dest, bak in backups:
            try:
                if bak.exists():
                    os.replace(bak, dest)
            except OSError:
                pass
        raise ExportError(f"导出失败：{exc}") from exc
    finally:
        for tmp_p in temps:
            try:
                if tmp_p.exists():
                    os.remove(tmp_p)
            except OSError:
                pass
        for _dest, bak in backups:
            try:
                if bak.exists():
                    os.remove(bak)
            except OSError:
                pass


def targets_for(base: str, fmt: str, sides: list[str]) -> list[ExportTarget]:
    """Build output names: single side = chosen filename; A+B = name-A / name-B."""
    info = FORMATS[fmt]
    ext = info["ext"]
    p = Path(base)
    # normalise the extension to the selected format
    stem = p.name
    lower = stem.lower()
    changed = False
    for known in (".png", ".jpg", ".jpeg", ".tiff", ".tif"):
        if lower.endswith(known):
            stem = stem[: -len(known)]
            changed = True
            break
    if not changed and p.suffix and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".tiff", ".tif"):
        stem = p.stem
    out_dir = p.parent
    if len(sides) == 1 and sides[0] == "A":
        return [ExportTarget("A", str(out_dir / (stem + ext)))]
    if len(sides) == 1 and sides[0] == "B":
        return [ExportTarget("B", str(out_dir / (stem + ext)))]
    return [ExportTarget(s, str(out_dir / f"{stem}-{s}{ext}")) for s in sides]
