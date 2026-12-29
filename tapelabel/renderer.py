# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Raster rendering + background image handling for the EF60 label."""
from __future__ import annotations

import math
import os
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps, ImageTk

from . import constants as C
from .layout import LabelLayout, build_layout, load_font, pt_to_px


class BackgroundError(Exception):
    """A background image cannot be loaded; message is Chinese and user-safe."""

    def __init__(self, message: str, *, detail: str | None = None):
        super().__init__(message)
        self.detail = detail


def background_token(path: str | None) -> tuple | None:
    """Cheap change token so a deleted/replaced file invalidates caches."""
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.abspath(path), st.st_mtime_ns, st.st_size)


class BackgroundProvider:
    """Loads/transposes/composites background images and caches scaled copies.

    - EXIF orientation is applied before dimensions are used.
    - transparency is composited on paper white, not converted to black.
    - scaled copies use an LRU keyed by (path, mtime, size, fit, zoom).
    - the unmodified full-resolution source is kept once per path.
    """

    def __init__(self, scaled_cache_size: int = 6):
        self._sources: OrderedDict[str, tuple[tuple, Image.Image]] = OrderedDict()
        self._scaled: OrderedDict[tuple, Image.Image] = OrderedDict()
        self._scaled_cache_size = max(1, int(scaled_cache_size))
        self._layers: OrderedDict[tuple, Image.Image] = OrderedDict()
        self._layer_cache_size = 5
        self._preview_masters: OrderedDict[tuple, Image.Image] = OrderedDict()

    def clear(self) -> None:
        self._scaled.clear()
        self._layers.clear()
        self._preview_masters.clear()

    def load_source(self, path: str) -> Image.Image:
        token = background_token(path)
        if token is None:
            raise BackgroundError("背景图文件不存在或不可读取。", detail=path)
        cached = self._sources.get(os.path.abspath(path))
        if cached and cached[0] == token:
            self._sources.move_to_end(os.path.abspath(path))
            return cached[1]
        try:
            with Image.open(path) as im:
                im.load()
                oriented = ImageOps.exif_transpose(im)
                if oriented.mode in ("RGBA", "LA", "PA") or (
                    oriented.mode == "P" and "transparency" in oriented.info
                ):
                    rgba = oriented.convert("RGBA")
                    paper = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                    oriented = Image.alpha_composite(paper, rgba).convert("RGB")
                elif oriented.mode != "RGB":
                    oriented = oriented.convert("RGB")
                else:
                    oriented = oriented.copy()
        except BackgroundError:
            raise
        except Exception as exc:  # Pillow raises many distinct types
            raise BackgroundError("无法读取背景图，请确认图片未损坏或格式受支持。", detail=str(exc)) from exc
        self._sources[os.path.abspath(path)] = (token, oriented)
        while len(self._sources) > 4:
            self._sources.popitem(last=False)
        return oriented

    def get_scaled(self, path: str, fit: str, zoom: float,
                   canvas_size: tuple[int, int] = (C.CW, C.CH)) -> Image.Image:
        token = background_token(path)
        if token is None:
            raise BackgroundError("背景图文件不存在或不可读取。", detail=path)
        W, H = canvas_size
        zoom = float(zoom)
        key = (token, fit, round(zoom, 4), W, H)
        if key in self._scaled:
            self._scaled.move_to_end(key)
            return self._scaled[key]
        src = self.load_source(path)
        sw, sh = src.size
        if sw <= 0 or sh <= 0:
            raise BackgroundError("背景图尺寸无效。")
        if fit == "contain":
            base = min(W / sw, H / sh)
        elif fit == "cover":
            base = max(W / sw, H / sh)
        else:
            base = W / sw
        scale = base * zoom / 100.0
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        try:
            scaled = src.resize((nw, nh), Image.Resampling.LANCZOS)
        except Exception as exc:
            raise BackgroundError("背景图缩放失败，图片可能过大。", detail=str(exc)) from exc
        self._scaled[key] = scaled
        while len(self._scaled) > self._scaled_cache_size:
            self._scaled.popitem(last=False)
        return scaled

    def get_layer(self, path: str, fit: str, zoom: float, x_mm: float, y_mm: float,
                  gloss: float, canvas_size: tuple[int, int] = (C.CW, C.CH),
                  *, preview: bool = False) -> Image.Image:
        """Build a canvas-sized background layer, resampling only visible pixels.

        The V26 implementation resized the complete source for every zoom value
        (a 24 MP image at 400 % became an ~8700 px wide intermediate), then
        pasted it and blended gloss on every text keystroke.  Here we crop the
        source to what the canvas can actually see, resize only that box to at
        most canvas size, blend only the visible piece, and cache the finished
        layer.  Typing later only copies this layer.
        """
        token = background_token(path)
        if token is None:
            raise BackgroundError("背景图文件不存在或不可读取。", detail=path)
        W, H = int(canvas_size[0]), int(canvas_size[1])
        zoom = float(zoom)
        gloss = max(0.0, min(1.0, float(gloss) / 100.0))
        key = (token, fit, round(zoom, 4), round(float(x_mm), 3), round(float(y_mm), 3),
               round(gloss, 4), W, H, bool(preview))
        cached = self._layers.get(key)
        if cached is not None:
            self._layers.move_to_end(key)
            return cached
        src = self.load_source(path)
        sw, sh = src.size
        if sw <= 0 or sh <= 0:
            raise BackgroundError("背景图尺寸无效。")
        base_src, sw, sh = src, sw, sh
        if preview and sw > W * 2:
            # A ~2x-preview mipmap is plenty for on-screen fitting and makes
            # pan/zoom/gloss slider changes cheap. Export still uses the full
            # source in get_layer(preview=False).
            target_w = max(1, W * 2)
            mkey = (token, target_w)
            master = self._preview_masters.get(mkey)
            if master is None:
                target_h = max(1, int(round(sh * target_w / sw)))
                try:
                    master = src.resize((target_w, target_h), Image.Resampling.LANCZOS)
                except Exception as exc:
                    raise BackgroundError("背景图缩放失败，图片可能过大。", detail=str(exc)) from exc
                self._preview_masters[mkey] = master
                while len(self._preview_masters) > 2:
                    self._preview_masters.popitem(last=False)
            else:
                self._preview_masters.move_to_end(mkey)
            base_src = master
            sw, sh = master.size
        if fit == "contain":
            base = min(W / sw, H / sh)
        elif fit == "cover":
            base = max(W / sw, H / sh)
        else:
            base = W / sw
        scale = base * zoom / 100.0
        if scale <= 0:
            raise BackgroundError("背景图缩放比例无效。")
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        sx, sy = W / C.CW, H / C.CH
        px = int(round((W - nw) / 2.0 + float(x_mm) * C.MM_TO_PX * sx))
        py = int(round((H - nh) / 2.0 + float(y_mm) * C.MM_TO_PX * sy))
        dx0, dy0 = max(0, px), max(0, py)
        dx1, dy1 = min(W, px + nw), min(H, py + nh)
        layer = Image.new("RGB", (W, H), C.PAPER_WHITE)
        if dx1 > dx0 and dy1 > dy0:
            # Source box that maps to the visible part of the canvas.
            bx0 = max(0.0, min(float(sw), (dx0 - px) / scale))
            by0 = max(0.0, min(float(sh), (dy0 - py) / scale))
            bx1 = max(0.0, min(float(sw), (dx1 - px) / scale))
            by1 = max(0.0, min(float(sh), (dy1 - py) / scale))
            if bx1 <= bx0 or by1 <= by0:
                raise BackgroundError("背景图缩放结果无效。")
            try:
                piece = base_src.resize((dx1 - dx0, dy1 - dy0), Image.Resampling.LANCZOS,
                                        box=(bx0, by0, bx1, by1))
            except Exception as exc:
                raise BackgroundError("背景图缩放失败，图片可能过大。", detail=str(exc)) from exc
            if gloss > 0:
                piece = Image.blend(piece, Image.new("RGB", piece.size, (0, 0, 0)), gloss)
            layer.paste(piece, (dx0, dy0))
        self._layers[key] = layer
        while len(self._layers) > self._layer_cache_size:
            self._layers.popitem(last=False)
        return layer

    def offset_limits_mm(self, path: str, fit: str, zoom: float) -> tuple[float, float]:
        """Maximum ±X/±Y offsets (mm) before the image is completely off-canvas.

        The image is centred at offset 0. At the positive boundary its left
        edge sits at the right canvas edge; at the negative boundary its right
        edge sits at the left canvas edge. Bounds depend on source pixels,
        fit mode and zoom, so they are recalculated whenever those change.
        Values are rounded up to 0.1 mm so the UI maximum really clears the
        canvas (no leftover 1px strip from rounding down).
        """
        src = self.load_source(path)
        sw, sh = src.size
        if sw <= 0 or sh <= 0:
            raise BackgroundError("背景图尺寸无效。")
        if fit == "contain":
            base = min(C.CW / sw, C.CH / sh)
        elif fit == "cover":
            base = max(C.CW / sw, C.CH / sh)
        else:
            base = C.CW / sw
        scale = base * float(zoom) / 100.0
        if not math.isfinite(scale) or scale <= 0:
            raise BackgroundError("背景图缩放比例无效。")
        # Use the same rounded destination size as the renderer, so the
        # boundary corresponds to what is actually drawn.
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        xlim = (C.CW + nw) / (2.0 * C.MM_TO_PX)
        ylim = (C.CH + nh) / (2.0 * C.MM_TO_PX)
        xlim = max(0.1, math.ceil(xlim * 10.0 - 1e-7) / 10.0)
        ylim = max(0.1, math.ceil(ylim * 10.0 - 1e-7) / 10.0)
        return xlim, ylim

    def thumbnail(self, path: str, size: tuple[int, int]) -> Image.Image:
        src = self.load_source(path)
        im = src.copy()
        im.thumbnail(size, Image.Resampling.LANCZOS)
        return im


def rounded_rect_path(x0, y0, x1, y1, r, n=24):
    pts = []

    def arc(cx, cy, a0, a1):
        for i in range(n + 1):
            a = math.radians(a0 + (a1 - a0) * i / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))

    arc(x1 - r, y0 + r, 270, 360)
    pts.append((x1, y1 - r))
    arc(x1 - r, y1 - r, 0, 90)
    pts.append((x0 + r, y1))
    arc(x0 + r, y1 - r, 90, 180)
    pts.append((x0, y0 + r))
    arc(x0 + r, y0 + r, 180, 270)
    pts.append(pts[0])
    return pts


def point_at(pts, dists, d):
    if d <= 0:
        return pts[0]
    if d >= dists[-1]:
        return pts[-1]
    for i in range(1, len(pts)):
        if dists[i] >= d:
            seg = dists[i] - dists[i - 1]
            t = (d - dists[i - 1]) / seg if seg else 0
            return (pts[i - 1][0] + (pts[i][0] - pts[i - 1][0]) * t,
                    pts[i - 1][1] + (pts[i][1] - pts[i - 1][1]) * t)
    return pts[-1]


def draw_dashed_round_rect(draw: ImageDraw.ImageDraw, xy, r, color, width=4,
                           dash=7.3, gap=2.4):
    pts = rounded_rect_path(*xy, r)
    dists = [0.0]
    for i in range(1, len(pts)):
        dists.append(dists[-1] + math.dist(pts[i - 1], pts[i]))
    total = dists[-1]
    if total <= 0 or dash <= 0:
        return
    pos = 0.0
    gap = max(0.05, float(gap))
    while pos < total:
        end = min(pos + dash, total)
        draw.line([point_at(pts, dists, pos), point_at(pts, dists, end)],
                  fill=color, width=max(1, int(round(width))))
        pos = end + gap


def _state_render_key(state, side: str) -> tuple:
    """Everything that affects one rendered side (excluding the other side)."""
    return (
        tuple(state.songs_for(side)), state.side_letter(side),
        state.font_side, state.font_song, state.font_right,
        state.type1, state.type2, state.model,
        tuple(state.text_color), tuple(state.cut_color),
        state.bg_path, background_token(state.bg_path),
        state.bg_x, state.bg_y, state.bg_zoom, state.bg_gloss, state.bg_fit,
        state.cut_enabled, state.cut_dash_mm, state.cut_gap_mm, state.cut_width_mm,
    )


class LabelRenderer:
    def __init__(self):
        self.background = BackgroundProvider()
        self._cache: dict[str, tuple[tuple, Image.Image, LabelLayout]] = {}
        self._preview_cache: dict[str, tuple[tuple, Image.Image, LabelLayout]] = {}
        self._layout_cache: dict[str, tuple[tuple, LabelLayout]] = {}
        self._mask_cache: OrderedDict[tuple, Image.Image] = OrderedDict()

    def invalidate(self) -> None:
        self._cache.clear()
        self._preview_cache.clear()
        self._layout_cache.clear()
        self._mask_cache.clear()
        self.background.clear()

    @staticmethod
    def _layout_key(state, side: str) -> tuple:
        return (
            tuple(state.songs_for(side)), state.side_letter(side),
            state.font_side, state.font_song, state.font_right,
            state.type1, state.type2, state.model,
        )

    def _layout_for(self, state, side: str) -> LabelLayout:
        key = self._layout_key(state, side)
        cached = self._layout_cache.get(side)
        if cached is not None and cached[0] == key:
            return cached[1]
        layout = build_layout(state, side)
        self._layout_cache[side] = (key, layout)
        return layout

    def render(self, state, side: str) -> tuple[Image.Image, LabelLayout]:
        side = "A" if side == "A" else "B"
        key = _state_render_key(state, side)
        cached = self._cache.get(side)
        if cached and cached[0] == key:
            return cached[1], cached[2]
        layout = self._layout_for(state, side)
        img = self._draw(state, side, layout, C.CW, C.CH, preview=False)
        self._cache[side] = (key, img, layout)
        return img, layout

    def render_preview(self, state, side: str, width: int, height: int) -> tuple[Image.Image, LabelLayout]:
        """Render natively at the on-screen pixel size (no 600 DPI downsample).

        Layout/validation still use the full 600 DPI metrics.  Drawing scales
        coordinates/fonts to the requested preview size, which removes the
        17.6 ms-per-side LANCZOS resize that V26 did on every keystroke.
        """
        side = "A" if side == "A" else "B"
        width, height = max(2, int(width)), max(2, int(height))
        key = (_state_render_key(state, side), width, height)
        cached = self._preview_cache.get(side)
        if cached and cached[0] == key:
            return cached[1], cached[2]
        layout = self._layout_for(state, side)
        img = self._draw(state, side, layout, width, height, preview=True)
        self._preview_cache[side] = (key, img, layout)
        return img, layout

    def _cut_mask(self, state, width: int, height: int) -> Image.Image:
        key = (width, height, round(float(state.cut_dash_mm), 4),
               round(float(state.cut_gap_mm), 4), round(float(state.cut_width_mm), 4))
        cached = self._mask_cache.get(key)
        if cached is not None:
            self._mask_cache.move_to_end(key)
            return cached
        sx, sy = width / C.CW, height / C.CH
        mask = Image.new("L", (width, height), 0)
        md = ImageDraw.Draw(mask)
        dash = max(0.1, float(state.cut_dash_mm) * C.MM_TO_PX * sx)
        gap = max(0.1, float(state.cut_gap_mm) * C.MM_TO_PX * sx)
        wpx = max(1, int(round(float(state.cut_width_mm) * C.MM_TO_PX * sx)))
        for x0, y0, x1, y1 in (
            (C.HOLE_X, C.HOLE_Y, C.HOLE_X + C.HOLE_W, C.HOLE_Y + C.HOLE_H),
            (C.OUT_X, C.OUT_Y, C.OUT_X + C.OUT_W, C.OUT_Y + C.OUT_H),
        ):
            draw_dashed_round_rect(md, [x0 * sx, y0 * sy, x1 * sx, y1 * sy],
                                   C.RADIUS * sx, 255, width=wpx, dash=dash, gap=gap)
        self._mask_cache[key] = mask
        while len(self._mask_cache) > 12:
            self._mask_cache.popitem(last=False)
        return mask

    def _draw(self, state, side: str, layout: LabelLayout, width: int, height: int,
              *, preview: bool = False) -> Image.Image:
        sx, sy = width / C.CW, height / C.CH
        if state.bg_path:
            # get_layer already includes fit/zoom/offset/gloss on a paper-white
            # canvas; copying the cached layer is much cheaper than rebuilding.
            img = self.background.get_layer(
                state.bg_path, state.bg_fit, state.bg_zoom, state.bg_x, state.bg_y,
                state.bg_gloss, (width, height), preview=preview).copy()
        else:
            img = Image.new("RGB", (width, height), C.PAPER_WHITE)
        d = ImageDraw.Draw(img)

        if state.cut_enabled:
            mask = self._cut_mask(state, width, height)
            img.paste(tuple(state.cut_color), (0, 0), mask)

        col = tuple(state.text_color)

        # side letter — same anchor as V25 / template (middle of the left strip)
        sl = layout.side_letter
        if sl.text:
            d.text((C.HOLE_X * 0.5 * sx, (C.HOLE_Y + C.HOLE_H * 0.5) * sy), sl.text,
                   font=load_font(max(1, int(round(sl.font_px * sx)))), fill=col, anchor="mm")

        # playlist lines — clipped by layout to the safe top strip on overflow
        sg = layout.songs
        if sg.draw_lines:
            font = load_font(max(1, int(round(sg.font_px * sx))))
            for i, line in enumerate(sg.draw_lines):
                d.text((width * 0.5, (sg.first_center_y + i * sg.line_height) * sy), line,
                       font=font, fill=col, anchor="mm")

        # bottom-right information block
        inf = layout.info
        f_small = load_font(max(1, int(round(inf.base_px * sx))))
        f_model = load_font(max(1, int(round(inf.model_px * sx))))
        if inf.model:
            d.text((inf.right_x * sx, inf.info_cy * sy), inf.model, font=f_model, fill=col, anchor="rm")
        if inf.type1:
            d.text((inf.small_right * sx, inf.line1_y * sy), inf.type1, font=f_small, fill=col, anchor="rm")
        if inf.type2:
            d.text((inf.small_right * sx, inf.line2_y * sy), inf.type2, font=f_small, fill=col, anchor="rm")
        return img


def make_preview_photo(image: Image.Image, width: int, height: int):
    """Return a Tk PhotoImage for *image* at the requested preview size.

    Kept here (rather than in Tk UI code) so UI resize logic cannot accidentally
    be mixed with the fixed export DPI constants.
    """
    width, height = max(1, int(width)), max(1, int(height))
    if image.size == (width, height):
        return ImageTk.PhotoImage(image)
    resized = image.resize((width, height), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(resized)
