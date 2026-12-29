# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Pure text layout / fitting / validation shared by preview, export and tests.

Nothing in this module touches Tk.  Given a :class:`LabelState` it produces a
complete layout (font sizes actually used, wrapped lines, positions) and tells
the caller whether the content fits the safe areas of the EF60 template.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

from . import constants as C

# ---------------------------------------------------------------------------
# fonts / measuring
# ---------------------------------------------------------------------------

_FONT_CANDIDATES = (
    ("msyhbd.ttc", 1),   # Microsoft YaHei UI Bold — the PSDT template font
    ("msyhbd.ttc", 0),
    ("msyh.ttc", 1),
    ("msyh.ttc", 0),
    ("simhei.ttf", 0),
    ("arial.ttf", 0),
    ("/System/Library/Fonts/PingFang.ttc", 0),
    ("PingFang.ttc", 0),
    ("NotoSansCJK-Regular.ttc", 0),
)

_font_cache: dict[int, ImageFont.FreeTypeFont] = {}
_draw = ImageDraw.Draw(Image.new("RGB", (8, 8)))


def pt_to_px(pt: float) -> int:
    try:
        value = float(pt)
    except (TypeError, ValueError):
        value = 12.0
    return max(1, int(round(value * C.DPI / 72.0)))


def px_to_pt(px: float) -> float:
    return round(float(px) * 72.0 / C.DPI, 3)


def load_font(size_px: int) -> ImageFont.FreeTypeFont:
    size_px = max(1, int(round(size_px)))
    if size_px in _font_cache:
        return _font_cache[size_px]
    font = None
    for name, index in _FONT_CANDIDATES:
        try:
            font = ImageFont.truetype(name, size_px, index=index)
            break
        except Exception:
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size=size_px)
        except Exception:
            font = ImageFont.load_default()
    _font_cache[size_px] = font
    return font


def text_width(text: str, font: ImageFont.FreeTypeFont) -> float:
    if not text:
        return 0.0
    try:
        return float(font.getlength(text))
    except Exception:
        b = _draw.textbbox((0, 0), text, font=font)
        return float(b[2] - b[0])


def ink_box(text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int, int, int]:
    if not text:
        return (0, 0, 0, 0)
    try:
        return tuple(int(v) for v in font.getbbox(text))
    except Exception:
        return _draw.textbbox((0, 0), text, font=font)


def format_number(value: float, decimals: int = 2) -> str:
    """Format a number without noisy trailing zeros."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    s = f"{v:.{decimals}f}".rstrip("0").rstrip(".")
    return s or "0"


# ---------------------------------------------------------------------------
# song tokenising / wrapping
# ---------------------------------------------------------------------------

def split_song_tokens(text: str) -> list[str]:
    """Split on bullet or a spaced middle dot, preserving in-word middle dots."""
    tokens, cur = [], []
    n = len(text)
    for i, ch in enumerate(text):
        if ch == "\u2022":  # •
            tokens.append("".join(cur)); cur = []
        elif ch in ("\u00b7", "\u30fb"):  # · or ・
            prev_ws = (i == 0) or text[i - 1].isspace()
            next_ws = (i == n - 1) or text[i + 1].isspace()
            if prev_ws or next_ws:
                tokens.append("".join(cur)); cur = []
            else:
                cur.append(ch)
        else:
            cur.append(ch)
    tokens.append("".join(cur))
    return [t.strip() for t in tokens if t.strip()]


def _split_token_to_width(token: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """Split a token that is wider than max_w, preserving every character.

    For Latin text we prefer breaking at the last space in the fitting prefix;
    CJK and long unbroken runs are split by character.  Concatenating the
    returned chunks always reconstructs the original token exactly.
    """
    if not token or text_width(token, font) <= max_w:
        return [token] if token else []
    chunks: list[str] = []
    rest = token
    max_w = max(1.0, float(max_w))
    while rest and text_width(rest, font) > max_w:
        lo, hi, best = 1, len(rest), 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if text_width(rest[:mid], font) <= max_w:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        prefix = rest[:best]
        sp = prefix.rfind(" ")
        cut = sp + 1 if sp >= 1 else best
        cut = max(1, min(cut, len(rest)))
        chunks.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        chunks.append(rest)
    return chunks


def wrap_song_titles(tokens: Iterable[str], font: ImageFont.FreeTypeFont, max_w: float,
                     sep: str = C.SONG_SEP) -> list[str]:
    if not tokens:
        return []
    lines: list[str] = []
    cur = ""
    for token in tokens:
        chunks = _split_token_to_width(token, font, max_w)
        for j, chunk in enumerate(chunks):
            if j == 0:
                # first chunk of a new song: separator only when placed mid-line
                if not cur:
                    cur = chunk
                elif text_width(cur + sep + chunk, font) <= max_w:
                    cur = cur + sep + chunk
                else:
                    lines.append(cur); cur = chunk
            else:
                # continuation of the same song — no separator
                if not cur:
                    cur = chunk.lstrip()
                elif text_width(cur + chunk, font) <= max_w:
                    cur += chunk
                else:
                    lines.append(cur); cur = chunk.lstrip()
    if cur:
        lines.append(cur)
    return [ln.rstrip() for ln in lines if ln.strip()]


def ellipsize(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> str:
    if text_width(text, font) <= max_w:
        return text
    ell = "…"
    if text_width(text + ell, font) <= max_w:
        return text + ell
    lo, hi, best = 0, len(text), 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if text_width(text[:mid].rstrip() + ell, font) <= max_w:
            best = mid; lo = mid + 1
        else:
            hi = mid - 1
    piece = text[:best].rstrip()
    return (piece + ell) if piece else ell


# ---------------------------------------------------------------------------
# layout dataclasses
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SongLayout:
    requested_pt: float
    font_px: int
    font_pt: float
    lines: tuple[str, ...]          # all wrapped logical lines
    draw_lines: tuple[str, ...]     # lines actually painted (truncated on overflow)
    line_height: int
    block_height: int
    first_center_y: float
    area: tuple[int, int, int, int]  # x0, y0, x1, y1 pixels
    fits: bool
    shrunk: bool
    overflow_px: int
    title_count: int


@dataclass(frozen=True)
class InfoLayout:
    requested_pt: float
    base_px: int
    base_pt: float
    model_px: int
    model_pt: float
    type1: str
    type2: str
    model: str
    right_x: int
    small_right: float
    info_cy: float
    line1_y: float
    line2_y: float
    fits: bool
    shrunk: bool
    widest: float
    avail_w: float
    model_w: float
    overflow_reason: str


@dataclass(frozen=True)
class SideLetterLayout:
    text: str
    requested_pt: float
    font_px: int
    font_pt: float
    width: float
    max_width: float
    fits: bool
    shrunk: bool


@dataclass(frozen=True)
class LabelLayout:
    side: str
    songs: SongLayout
    info: InfoLayout
    side_letter: SideLetterLayout

    @property
    def fits(self) -> bool:
        return self.songs.fits and self.info.fits and self.side_letter.fits

    def blockers(self) -> list[str]:
        """Reasons this side may not be exported (already auto-shrunk where allowed)."""
        out: list[str] = []
        if not self.songs.fits:
            out.append(
                f"歌单超出文字安全区（{len(self.songs.lines)} 行，最小字号仍溢出 {self.songs.overflow_px}px）"
            )
        if not self.info.fits:
            out.append(self.info.overflow_reason or "右下角底部信息超出安全区")
        if not self.side_letter.fits:
            out.append("面字母过大，超出左侧区域")
        return out

    def fit_note(self) -> str:
        notes: list[str] = []
        if self.songs.shrunk:
            notes.append(f"歌名已自动从 {format_number(self.songs.requested_pt)}pt 缩小到 "
                         f"{format_number(self.songs.font_pt)}pt")
        if self.info.shrunk:
            notes.append(f"右下小字已自动从 {format_number(self.info.requested_pt)}pt 缩小到 "
                         f"{format_number(self.info.base_pt)}pt")
        if self.side_letter.shrunk:
            notes.append(f"面字母已自动缩小到 {format_number(self.side_letter.font_pt)}pt")
        return "；".join(notes)


# ---------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------

def _song_area() -> tuple[int, int, int, int]:
    pad_x = int(round(C.SONG_PAD_X_MM * C.MM_TO_PX))
    pad_y = int(round(C.SONG_PAD_Y_MM * C.MM_TO_PX))
    return (C.OUT_X + pad_x, C.OUT_Y + pad_y,
            C.OUT_X + C.OUT_W - pad_x, C.HOLE_Y - pad_y)


def build_song_layout(state, side: str) -> SongLayout:
    songs = [s for s in state.songs_for(side) if str(s).strip()]
    tokens = split_song_tokens(C.SONG_SEP.join(s.strip() for s in songs)) if songs else []
    requested_pt = float(state.font_song)
    start_px = pt_to_px(requested_pt)
    threshold_pt = min(requested_pt, C.MIN_SONG_PT)
    min_px = min(start_px, pt_to_px(threshold_pt))
    x0, y0, x1, y1 = _song_area()
    max_w, avail = x1 - x0, y1 - y0
    count = len(tokens)

    def layout_at(px: int, shrunk: bool, fits: bool) -> SongLayout:
        font = load_font(px)
        lines = wrap_song_titles(tokens, font, max_w, C.SONG_SEP)
        lh = max(1, int(round(px * 1.35)))
        block = (len(lines) - 1) * lh + px if lines else 0
        if fits:
            top = y0 + (avail - block) / 2.0
            first_cy = top + px / 2.0
            draw_lines = tuple(lines)
            overflow = 0
        else:
            top = float(y0)
            first_cy = top + px / 2.0
            # Number of complete lines that physically fit.  If even one does
            # not fit, draw nothing and let the warning describe the overflow.
            if avail >= px:
                n_fit = max(1, (avail - px) // lh + 1)
            else:
                n_fit = 0
            n_fit = min(n_fit, len(lines))
            draw_lines_list = list(lines[:n_fit])
            if draw_lines_list and n_fit < len(lines):
                original = draw_lines_list[-1]
                with_ell = ellipsize(original + "…", font, max_w)
                draw_lines_list[-1] = with_ell if text_width(with_ell, font) <= max_w else original
            draw_lines = tuple(draw_lines_list)
            overflow = max(0, int(round(block - avail)))
        return SongLayout(
            requested_pt=requested_pt, font_px=px, font_pt=px_to_pt(px),
            lines=tuple(lines), draw_lines=draw_lines, line_height=lh,
            block_height=block, first_center_y=first_cy, area=(x0, y0, x1, y1),
            fits=fits, shrunk=shrunk, overflow_px=overflow, title_count=count,
        )

    if not tokens:
        return layout_at(start_px, False, True)
    for px in range(start_px, min_px - 1, -1):
        font = load_font(px)
        lines = wrap_song_titles(tokens, font, max_w, C.SONG_SEP)
        lh = max(1, int(round(px * 1.35)))
        block = (len(lines) - 1) * lh + px if lines else 0
        if block <= avail:
            return layout_at(px, px < start_px, True)
    return layout_at(min_px, min_px < start_px, False)


def build_info_layout(state) -> InfoLayout:
    requested_pt = float(state.font_right)
    start_px = pt_to_px(requested_pt)
    threshold_pt = min(requested_pt, C.MIN_INFO_PT)
    min_px = min(start_px, pt_to_px(threshold_pt))
    right_x = C.OUT_X + C.OUT_W - int(round(C.INFO_MARGIN_MM * C.MM_TO_PX))
    bottom_y = C.OUT_Y + C.OUT_H - int(round(C.INFO_MARGIN_MM * C.MM_TO_PX))
    gap_px = int(round(C.INFO_GAP_MM * C.MM_TO_PX))
    left_limit = C.OUT_X
    type1 = str(state.type1).replace("\r", " ").replace("\n", " ")
    type2 = str(state.type2).replace("\r", " ").replace("\n", " ")
    model = str(state.model).replace("\r", " ").replace("\n", " ")

    def measure_at(base_px: int) -> dict:
        small = load_font(base_px)
        model_px = max(1, int(round(base_px * C.MODEL_RATIO)))
        model_font = load_font(model_px)
        mb = ink_box(model, model_font)
        model_h = mb[3] - mb[1]
        model_w = mb[2] - mb[0]
        small_right = right_x - model_w - gap_px
        avail_w = small_right - left_limit
        widest = max(text_width(type1, small), text_width(type2, small))
        fits = (model_w <= right_x - left_limit) and (
            widest <= 0 or (small_right >= left_limit and widest <= avail_w)
        )
        return dict(base_px=base_px, small=small, model_px=model_px, model_font=model_font,
                    model_h=model_h, model_w=model_w, small_right=small_right,
                    avail_w=avail_w, widest=widest, fits=fits)

    chosen = None
    for px in range(start_px, min_px - 1, -1):
        m = measure_at(px)
        if m["fits"]:
            chosen = m
            break
    if chosen is None:
        chosen = measure_at(min_px)
    small = chosen["small"]
    model_px = chosen["model_px"]
    model_w = chosen["model_w"]
    model_h = chosen["model_h"]
    small_h = getattr(small, "size", chosen["base_px"])
    info_cy = bottom_y - model_h / 2.0
    model_top = info_cy - model_h / 2.0
    model_bot = info_cy + model_h / 2.0
    if model_h >= 2 * small_h:
        line1_y = model_top + small_h / 2.0
        line2_y = model_bot - small_h / 2.0
    else:
        line1_y = info_cy - small_h * 0.7
        line2_y = info_cy + small_h * 0.7
    fits = bool(chosen["fits"])
    if fits:
        reason = ""
    elif model_w > right_x - left_limit:
        reason = "型号文字超出右下角安全区"
    else:
        reason = "右下角小字超出安全区"
    return InfoLayout(
        requested_pt=requested_pt,
        base_px=chosen["base_px"], base_pt=px_to_pt(chosen["base_px"]),
        model_px=model_px, model_pt=px_to_pt(model_px),
        type1=type1, type2=type2, model=model,
        right_x=right_x, small_right=chosen["small_right"], info_cy=info_cy,
        line1_y=line1_y, line2_y=line2_y, fits=fits,
        shrunk=chosen["base_px"] < start_px, widest=chosen["widest"],
        avail_w=chosen["avail_w"], model_w=model_w, overflow_reason=reason,
    )


def build_side_letter_layout(state, side: str) -> SideLetterLayout:
    text = state.side_letter(side)
    requested_pt = float(state.font_side)
    start_px = pt_to_px(requested_pt)
    min_px = min(start_px, pt_to_px(min(requested_pt, C.MIN_SIDE_PT)))
    max_w = C.HOLE_X - 2 * int(round(C.SIDE_PAD_MM * C.MM_TO_PX))
    # Keep tall glyphs inside the cut line as well.
    max_h = C.HOLE_H - 2 * int(round(0.6 * C.MM_TO_PX))
    chosen = None
    for px in range(start_px, min_px - 1, -1):
        w = text_width(text, load_font(px))
        if px <= max_h and w <= max_w:
            chosen = (px, w, True)
            break
    if chosen is None:
        px = min_px
        chosen = (px, text_width(text, load_font(px)), False)
    px, w, fits = chosen
    return SideLetterLayout(text=text, requested_pt=requested_pt, font_px=px, font_pt=px_to_pt(px),
                            width=float(w), max_width=float(max_w), fits=fits, shrunk=px < start_px)


def build_layout(state, side: str) -> LabelLayout:
    side = "A" if side == "A" else "B"
    return LabelLayout(
        side=side,
        songs=build_song_layout(state, side),
        info=build_info_layout(state),
        side_letter=build_side_letter_layout(state, side),
    )


# ---------------------------------------------------------------------------
# contrast helpers (used by the colour UI and tests)
# ---------------------------------------------------------------------------

def _channel(v: int) -> float:
    c = max(0, min(255, int(v))) / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = rgb[:3]
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)
