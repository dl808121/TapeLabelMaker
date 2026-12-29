# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Tkinter UI for Tape Label Maker 2.0.

The interface is deliberately built around four first-class flows:
1. playlist (the primary task) 2. typography/colour 3. background image
4. pre-press / template facts.  Export is a single colour-managed dialog.
"""
from __future__ import annotations

import os
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, ttk

from . import constants as C
from .constants import APP_NAME, APP_VERSION
from .dialogs import ExportDialog, MusicBrainzDialog, ask_text_dialog
from .exporter import ExportError, find_cmyk_profile
from .history import Timeline
from .layout import (build_layout, contrast_ratio, format_number, relative_luminance)
from .musicbrainz import is_managed_cover
from .presets import (PresetError, PresetStore, cut_fields_from_state,
                      text_fields_from_state)
from .project import (LabelState, ProjectError, load_project_file,
                      project_name_from_path, save_project_file)
from .renderer import (BackgroundError, LabelRenderer, background_token,
                       make_preview_photo)
from .widgets import NumberField, ScrollFrame, WheelRouter

PALETTE = {
    "bg": "#F3F4F6", "stage": "#EDF1F7", "surface": "#FFFFFF",
    "surface_alt": "#F8FAFC", "border": "#DCE2EA", "border_strong": "#CBD5E1",
    "text": "#111827", "muted": "#6B7280", "subtle": "#9CA3AF",
    "primary": "#2563EB", "primary_hover": "#1D4ED8", "primary_soft": "#E8F0FE",
    "a": "#2563EB", "b": "#7C3AED", "b_soft": "#F1EAFE",
    "success": "#047857", "warning": "#B45309", "warning_soft": "#FFF7ED",
    "danger": "#B91C1C", "danger_soft": "#FEF2F2",
    "warning_border": "#F59E0B", "danger_border": "#DC2626",
}

PREVIEW_MAX_LOGICAL = 720


class TapeLabelApp:
    def __init__(self, root: tk.Tk, preset_store: PresetStore | None = None):
        self.root = root
        self.palette = PALETTE
        self.ui_scale = max(0.8, min(3.0, float(root.winfo_fpixels("1i")) / 96.0))
        self.font_family = self._pick_font(root)
        self.state = LabelState()
        self.timeline = Timeline(self.state.to_dict())
        self.saved_path: str | None = None
        self.saved_snapshot = self.state.to_dict()
        self.last_export_dir: str | None = None

        self.renderer = LabelRenderer()
        self.preset_store = preset_store if preset_store is not None else PresetStore()
        self._wheel_router = WheelRouter(root)
        self._updating = False
        self._pointer_editing = False
        self._render_job = None
        self._commit_job = None
        self._preview_job = None
        self._closed = False

        self._rendered: dict[str, object] = {}
        self._layouts: dict[str, object] = {}
        self._render_errors: dict[str, str] = {}
        self._preview_photos: dict[str, object] = {}
        self._preview_cache: dict[str, tuple[tuple, object]] = {}
        self._preview_item_ids: dict[str, int | None] = {"A": None, "B": None}
        self._preview_width = 0
        self._preview_height = 0

        self._song_vars: dict[str, list[tk.StringVar]] = {"A": [], "B": []}
        self._rows: dict[str, list[dict]] = {"A": [], "B": []}
        self._song_sections: dict[str, tk.Frame] = {}
        self._song_hosts: dict[str, tk.Frame] = {}
        self._song_count_labels: dict[str, tk.Label] = {}
        self._drop_indicator: dict[str, tk.Frame] = {}

        self._drag = None
        self._drag_pointer = None
        self._drag_scroll_job = None
        self._float_label = None
        self._pending_focus_row: tuple[str, int] | None = None

        self._number_fields: dict[str, NumberField] = {}
        self._dbl_vars: dict[str, tk.DoubleVar] = {}
        self._bg_photo = None
        self._bg_nfs: list[NumberField] = []
        self._bg_scales: dict[str, ttk.Scale] = {}
        self._bg_limits_key: tuple | None = None
        self._bg_move_limits: tuple[float, float] | None = None
        self._bg_ttk_widgets: list[tk.Misc] = []
        self._preset_widgets: dict[str, dict] = {}
        self._mb_dialog = None

        self._setup_root()
        self._setup_style()
        self._create_vars()
        self._build_menu()
        self._build_ui()
        self._bind_text_traces()
        self._bind_shortcuts()
        self._apply_state(self.state.to_dict(), initial=True)
        self._refresh_preset_controls("text")
        self._refresh_preset_controls("cut")
        if self.preset_store.load_error:
            self.root.after(120, lambda: self._set_status(self.preset_store.load_error or "预设文件读取异常。", "warn"))
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(0, self._after_initial_layout)

    # ------------------------------------------------------------------ setup
    def px(self, logical: float) -> int:
        return int(round(float(logical) * self.ui_scale))

    @staticmethod
    def _pick_font(root):
        try:
            families = set(tkfont.families(root))
        except Exception:
            families = set()
        for name in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Arial"):
            if name in families:
                return name
        return "TkDefaultFont"

    def _setup_root(self):
        root = self.root
        root.title(APP_NAME)
        root.configure(bg=PALETTE["bg"])
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w = min(self.px(1380), max(self.px(980), sw - self.px(48)))
        h = min(self.px(900), max(self.px(650), sh - self.px(72)))
        w = min(w, sw - 16); h = min(h, sh - 40)
        x = max(0, (sw - w) // 2); y = max(0, (sh - h) // 2)
        root.geometry(f"{w}x{h}+{x}+{y}")
        root.minsize(min(self.px(1060), sw - 20), min(self.px(660), sh - 60))
        icon = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
        try:
            if icon.is_file():
                root.iconbitmap(default=str(icon))
        except Exception:
            pass

    def _setup_style(self):
        P, F, px = self.palette, self.font_family, self.px
        st = ttk.Style(self.root)
        self.style = st
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        try:
            self.root.option_add("*TCombobox*Listbox.font", (F, 10))
        except Exception:
            pass
        st.configure(".", font=(F, 10), background=P["bg"], foreground=P["text"],
                     bordercolor=P["border"], focuscolor=P["primary"])
        st.configure("TFrame", background=P["bg"])
        st.configure("Surface.TFrame", background=P["surface"])
        st.configure("TLabel", background=P["bg"], foreground=P["text"], font=(F, 10))

        # ---- buttons ----
        st.configure("TButton", font=(F, 10), padding=(px(12), px(6)),
                     background=P["surface_alt"], foreground=P["text"],
                     bordercolor=P["border_strong"], lightcolor=P["surface_alt"],
                     darkcolor=P["border_strong"], relief="flat", focuscolor=P["primary"])
        st.map("TButton",
               background=[("disabled", "#F3F4F6"), ("pressed", "#E2E8F0"), ("active", "#EEF2F7")],
               foreground=[("disabled", P["subtle"])],
               bordercolor=[("focus", P["primary"]), ("active", P["border_strong"])])
        st.configure("Accent.TButton", font=(F, 10, "bold"), padding=(px(16), px(7)),
                     background=P["primary"], foreground="#FFFFFF",
                     bordercolor=P["primary"], lightcolor=P["primary"],
                     darkcolor=P["primary"], focuscolor="#FFFFFF")
        st.map("Accent.TButton",
               background=[("disabled", "#E5E7EB"), ("pressed", P["primary_hover"]), ("active", P["primary_hover"])],
               foreground=[("disabled", P["subtle"])],
               bordercolor=[("disabled", "#E5E7EB"), ("active", P["primary_hover"])])
        st.configure("Small.TButton", font=(F, 9), padding=(px(8), px(4)))
        st.configure("Icon.TButton", font=(F, 11), padding=(px(5), px(1)),
                     background=P["surface"], foreground=P["muted"],
                     bordercolor=P["surface"], lightcolor=P["surface"], darkcolor=P["surface"])
        st.map("Icon.TButton",
               background=[("active", P["danger_soft"]), ("pressed", P["danger_soft"])],
               foreground=[("active", P["danger"])])
        st.configure("Link.TButton", font=(F, 9), padding=(px(4), px(2)),
                     background=P["surface"], foreground=P["primary"],
                     bordercolor=P["surface"], lightcolor=P["surface"], darkcolor=P["surface"])
        st.map("Link.TButton", foreground=[("active", P["primary_hover"])], background=[("active", P["surface"])])

        # ---- entries ----
        for name in ("TEntry", "TSpinbox"):
            st.configure(name, fieldbackground=P["surface"], foreground=P["text"],
                         bordercolor=P["border"], lightcolor=P["border"], darkcolor=P["border"],
                         insertcolor=P["text"], padding=(px(7), px(5)), font=(F, 10))
            st.map(name, bordercolor=[("focus", P["primary"])], lightcolor=[("focus", P["primary"])],
                   darkcolor=[("focus", P["primary"])],
                   fieldbackground=[("disabled", "#F3F4F6")], foreground=[("disabled", P["subtle"])])

        # ---- sliders ----
        st.configure("Horizontal.TScale", troughcolor="#E2E8F0", background=P["primary"],
                     bordercolor="#E2E8F0", lightcolor="#E2E8F0", darkcolor="#E2E8F0",
                     sliderlength=px(16), gripcount=0, relief="flat")
        st.map("Horizontal.TScale", background=[("disabled", "#CBD5E1")])

        # ---- scrollbars ----
        st.configure("Modern.Vertical.TScrollbar", troughcolor=P["surface"],
                     background="#CBD5E1", bordercolor=P["surface"],
                     lightcolor="#CBD5E1", darkcolor="#CBD5E1", arrowsize=px(10), relief="flat")
        st.map("Modern.Vertical.TScrollbar", background=[("active", P["primary"]), ("pressed", P["primary_hover"])])

        # ---- tabs ----
        st.configure("TNotebook", background=P["surface"], borderwidth=0, tabmargins=(0, 0, 0, 0))
        st.configure("TNotebook.Tab", padding=(px(14), px(8)), font=(F, 10),
                     background=P["surface_alt"], foreground=P["muted"], borderwidth=0,
                     lightcolor=P["surface"], darkcolor=P["surface"])
        st.map("TNotebook.Tab",
               background=[("selected", P["primary_soft"]), ("active", "#EEF2F8")],
               foreground=[("selected", P["primary"]), ("active", P["text"])],
               expand=[("selected", (0, 0, 0, px(2)))])

        # ---- checks / radios ----
        for name, bg in (("Surface.TRadiobutton", P["surface"]), ("Surface.TCheckbutton", P["surface"]),
                         ("BG.TCheckbutton", P["bg"])):
            st.configure(name, background=bg, foreground=P["text"], font=(F, 10),
                         indicatorcolor=P["surface"], focuscolor=P["primary"])
            st.map(name, background=[("active", bg)], indicatorcolor=[("selected", P["primary"])],
                   foreground=[("disabled", P["subtle"])])

        # ---- MusicBrainz tree ----
        st.configure("MB.Treeview", background=P["surface"], fieldbackground=P["surface"],
                     foreground=P["text"], font=(F, 10), rowheight=px(28), borderwidth=0,
                     relief="flat")
        st.map("MB.Treeview", background=[("selected", P["primary_soft"])],
               foreground=[("selected", P["text"])])
        st.configure("MB.Treeview.Heading", background="#F3F6FA", foreground=P["muted"],
                     font=(F, 9, "bold"), relief="flat", padding=(px(6), px(6)), borderwidth=0)
        st.map("MB.Treeview.Heading", background=[("active", "#E8EEF7")])

    def _create_vars(self):
        st = self.state
        self.v_side_a = tk.StringVar(value=st.side_a)
        self.v_side_b = tk.StringVar(value=st.side_b)
        self.v_type1 = tk.StringVar(value=st.type1)
        self.v_type2 = tk.StringVar(value=st.type2)
        self.v_model = tk.StringVar(value=st.model)
        self.v_bg_fit = tk.StringVar(value=st.bg_fit)
        self.v_cut_enabled = tk.BooleanVar(value=st.cut_enabled)
        self.v_text_preset = tk.StringVar(value="")
        self.v_cut_preset = tk.StringVar(value="")
        self._text_vars = {
            "side_a": self.v_side_a, "side_b": self.v_side_b,
            "type1": self.v_type1, "type2": self.v_type2, "model": self.v_model,
        }
        self._text_traces_bound = False

    def _build_menu(self):
        P = self.palette
        menubar = tk.Menu(self.root, tearoff=False)
        filemenu = tk.Menu(menubar, tearoff=False)
        filemenu.add_command(label="新建", accelerator="Ctrl+N", command=self.new_project)
        filemenu.add_command(label="打开工程…", accelerator="Ctrl+O", command=self.open_project)
        filemenu.add_command(label="保存", accelerator="Ctrl+S", command=self.save_project)
        filemenu.add_command(label="另存为…", accelerator="Ctrl+Shift+S", command=lambda: self.save_project(True))
        filemenu.add_separator()
        filemenu.add_command(label="导出…", accelerator="Ctrl+E", command=self.open_export_dialog)
        filemenu.add_separator()
        filemenu.add_command(label="退出", command=self._on_close)
        menubar.add_cascade(label="文件", menu=filemenu)

        editmenu = tk.Menu(menubar, tearoff=False)
        editmenu.add_command(label="撤销", accelerator="Ctrl+Z", command=self.undo)
        editmenu.add_command(label="重做", accelerator="Ctrl+Y", command=self.redo)
        editmenu.add_separator()
        editmenu.add_command(label="从 MusicBrainz 导入…", command=self.open_musicbrainz_dialog)
        menubar.add_cascade(label="编辑", menu=editmenu)

        helpmenu = tk.Menu(menubar, tearoff=False)
        helpmenu.add_command(label="模板规格与快捷键…", command=self._show_help)
        helpmenu.add_command(label="关于", command=self._show_about)
        menubar.add_cascade(label="帮助", menu=helpmenu)
        self.root.configure(menu=menubar)

    # ------------------------------------------------------------------ build UI
    def _build_ui(self):
        P, F, px = self.palette, self.font_family, self.px
        root = self.root

        # ---------------- top app bar ----------------
        top = tk.Frame(root, bg=P["surface"], height=px(62))
        top.pack(side="top", fill="x")
        top.pack_propagate(False)
        accent = tk.Frame(top, bg=P["primary"], width=px(4))
        accent.pack(side="left", fill="y", padx=(px(18), px(12)), pady=px(16))
        self.brand_label = tk.Label(top, text=APP_NAME, bg=P["surface"], fg=P["text"],
                                    font=(F, 15, "bold"))
        self.brand_label.pack(side="left", pady=px(14))
        self.project_label = tk.Label(top, text="未命名标签 · 未保存", bg=P["surface"],
                                      fg=P["muted"], font=(F, 9))
        self.project_label.pack(side="left", padx=(px(14), 0), pady=px(20))
        right = tk.Frame(top, bg=P["surface"]); right.pack(side="right", padx=px(18))
        self.export_btn = ttk.Button(right, text="导出…", style="Accent.TButton",
                                     command=self.open_export_dialog)
        self.export_btn.pack(side="right", padx=(px(12), 0))
        self.redo_btn = ttk.Button(right, text="重做", command=self.redo)
        self.redo_btn.pack(side="right", padx=(px(4), 0))
        self.undo_btn = ttk.Button(right, text="撤销", command=self.undo)
        self.undo_btn.pack(side="right", padx=(px(4), 0))

        # ---------------- status bar (bottom) ----------------
        self.statusbar = tk.Frame(root, bg=P["surface"], height=px(30),
                                  highlightthickness=1, highlightbackground=P["border"])
        self.statusbar.pack(side="bottom", fill="x")
        self.statusbar.pack_propagate(False)
        self.status_label = tk.Label(self.statusbar, text="就绪", bg=P["surface"], fg=P["muted"],
                                     font=(F, 9), anchor="w")
        self.status_label.pack(side="left", padx=(px(16), px(8)))
        self.meta_label = tk.Label(
            self.statusbar,
            text=f"{C.CW} × {C.CH} px  ·  {C.DPI} DPI  ·  92 × 42 mm（含出血）",
            bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="e")
        self.meta_label.pack(side="right", padx=(px(8), px(18)))

        # ---------------- content ----------------
        content = tk.Frame(root, bg=P["bg"])
        content.pack(side="top", fill="both", expand=True, padx=px(16), pady=px(12))
        self.content = content
        content.grid_rowconfigure(0, weight=1)
        content.grid_columnconfigure(0, weight=1)
        content.grid_columnconfigure(1, minsize=px(432), weight=0)

        left = tk.Frame(content, bg=P["bg"])
        left.grid(row=0, column=0, sticky="nsew", padx=(0, px(14)))
        self.left_col = left
        head = tk.Frame(left, bg=P["bg"]); head.pack(fill="x", pady=(0, px(8)))
        tk.Label(head, text="预览", bg=P["bg"], fg=P["text"], font=(F, 13, "bold")).pack(side="left")
        tk.Label(head, text="按可用宽度等比例显示 · 白纸安全区外会自动提醒",
                 bg=P["bg"], fg=P["muted"], font=(F, 9)).pack(side="left", padx=(px(10), 0), pady=px(3))

        self.stage_scroll = ScrollFrame(left, bg=P["bg"], wheel_router=self._wheel_router)
        self.stage_scroll.pack(fill="both", expand=True)
        stage_inner = self.stage_scroll.inner
        stage_inner.configure(padx=0, pady=0)
        self.preview_canvases = {}
        self.preview_cards = {}
        self.preview_wraps = {}
        self._side_status_labels = {}
        for side in ("A", "B"):
            holder = tk.Frame(stage_inner, bg=P["bg"])
            holder.pack(fill="x", pady=(0, px(14)))
            wrap = tk.Frame(holder, bg=P["bg"])
            wrap.pack(anchor="center")
            header = tk.Frame(wrap, bg=P["bg"]); header.pack(fill="x", pady=(0, px(5)))
            side_color = P["a"] if side == "A" else P["b"]
            tk.Label(header, text=f"  {side} 面  ", bg=side_color, fg="#FFFFFF",
                     font=(F, 10, "bold"), padx=px(5), pady=px(3)).pack(side="left")
            status = tk.Label(header, text="准备中…", bg=P["bg"], fg=P["muted"],
                              font=(F, 9), anchor="w", justify="left", wraplength=px(360))
            status.pack(side="left", padx=(px(10), 0), fill="x", expand=True)
            card = tk.Frame(wrap, bg=P["surface"], highlightthickness=1,
                            highlightbackground=P["border"])
            card.pack(fill="x")
            canvas = tk.Canvas(card, bg=P["surface"], highlightthickness=0, bd=0,
                               width=px(640), height=px(292))
            canvas.pack()
            canvas.create_text(px(320), px(146), text="正在渲染预览…", fill=P["muted"],
                               font=(F, 10))
            self.preview_canvases[side] = canvas
            self.preview_cards[side] = card
            self.preview_wraps[side] = wrap
            self._side_status_labels[side] = status
        self.stage_scroll._on_width = self._on_stage_width

        # ---------------- inspector ----------------
        self.right_col = tk.Frame(content, bg=P["surface"], highlightthickness=1,
                                  highlightbackground=P["border"], width=px(432))
        self.right_col.grid(row=0, column=1, sticky="ns")
        self.right_col.grid_propagate(False)
        self.notebook = ttk.Notebook(self.right_col)
        self.notebook.pack(fill="both", expand=True, padx=px(2), pady=px(2))
        self._right_scrolls = {}
        self._build_playlist_tab()
        self._build_style_tab()
        self._build_background_tab()
        self._build_prepress_tab()

    def _new_tab(self, key: str, title: str) -> tk.Frame:
        P, px = self.palette, self.px
        tab = tk.Frame(self.notebook, bg=P["surface"])
        self.notebook.add(tab, text=f"  {title}  ")
        sf = ScrollFrame(tab, bg=P["surface"], wheel_router=self._wheel_router)
        sf.pack(fill="both", expand=True)
        content = tk.Frame(sf.inner, bg=P["surface"])
        content.pack(fill="x", padx=px(18), pady=px(16))
        self._right_scrolls[key] = sf
        return content

    @staticmethod
    def _heading(parent, text, sub=None, *, bg, fg, muted, font_family, px, pady_top=0):
        tk.Label(parent, text=text, bg=bg, fg=fg, font=(font_family, 11, "bold"),
                 anchor="w").pack(fill="x", pady=(px(pady_top), px(4)))
        if sub:
            tk.Label(parent, text=sub, bg=bg, fg=muted, font=(font_family, 9),
                     anchor="w", justify="left", wraplength=px(335)).pack(fill="x", pady=(0, px(6)))

    @staticmethod
    def _separator(parent, bg, color, px, pady=12):
        tk.Frame(parent, bg=color, height=1).pack(fill="x", pady=px(pady))

    # ------------------------------------------------------------------ playlist tab
    def _build_playlist_tab(self):
        P, F, px = self.palette, self.font_family, self.px
        c = self._new_tab("playlist", "歌单")
        self._heading(c, "歌单", "每行一首；拖动左侧 ≡ 手柄可换序或跨面。也可以用右键 / Alt+↑↓←→ 移动。",
                      bg=P["surface"], fg=P["text"], muted=P["muted"], font_family=F, px=px)

        letters = tk.Frame(c, bg=P["surface"]); letters.pack(fill="x", pady=(0, px(4)))
        tk.Label(letters, text="A 面字母", bg=P["surface"], fg=P["muted"], font=(F, 9)).pack(side="left")
        ttk.Entry(letters, textvariable=self.v_side_a, width=4, justify="center").pack(
            side="left", padx=(px(6), px(18)))
        tk.Label(letters, text="B 面字母", bg=P["surface"], fg=P["muted"], font=(F, 9)).pack(side="left")
        ttk.Entry(letters, textvariable=self.v_side_b, width=4, justify="center").pack(
            side="left", padx=(px(6), 0))

        for side in ("A", "B"):
            color = P["a"] if side == "A" else P["b"]
            sec = tk.Frame(c, bg=P["surface"])
            sec.pack(fill="x", pady=(px(14), 0))
            self._song_sections[side] = sec
            header = tk.Frame(sec, bg=P["surface"]); header.pack(fill="x", pady=(0, px(5)))
            tk.Label(header, text=f"  {side} 面  ", bg=color, fg="#FFFFFF", font=(F, 10, "bold"),
                     padx=px(4), pady=px(2)).pack(side="left")
            count = tk.Label(header, text="0 首", bg=P["surface"], fg=P["muted"], font=(F, 9))
            count.pack(side="left", padx=(px(8), 0))
            self._song_count_labels[side] = count
            add_btn = ttk.Button(header, text="＋ 添加歌曲", style="Small.TButton",
                                 command=lambda s=side: self._add_song(s))
            add_btn.pack(side="right")
            host = tk.Frame(sec, bg=P["surface"])
            host.pack(fill="x")
            self._song_hosts[side] = host
            ind = tk.Frame(host, bg=color, height=max(2, px(2)))
            ind.place_forget()
            self._drop_indicator[side] = ind
            self._rebuild_song_rows(side)
            self._update_song_count(side)

    # ------------------------------------------------------------------ style tab
    def _build_style_tab(self):
        P, F, px = self.palette, self.font_family, self.px
        c = self._new_tab("style", "样式")
        self._heading(c, "文字与颜色", "两面共用这些样式；字体按 EF60 模板的 Microsoft YaHei UI Bold。",
                      bg=P["surface"], fg=P["text"], muted=P["muted"], font_family=F, px=px)

        grid = tk.Frame(c, bg=P["surface"]); grid.pack(fill="x")
        grid.grid_columnconfigure(1, weight=1)
        rows = (
            ("font_side", "面字母字号", C.MIN_FONT_SIDE, C.MAX_FONT_SIDE, "pt"),
            ("font_song", "歌名字号", C.MIN_FONT_SONG, C.MAX_FONT_SONG, "pt"),
            ("font_right", "右下小字字号", C.MIN_FONT_RIGHT, C.MAX_FONT_RIGHT, "pt"),
        )
        for r, (attr, label, lo, hi, unit) in enumerate(rows):
            tk.Label(grid, text=label, bg=P["surface"], fg=P["text"], font=(F, 10)).grid(
                row=r, column=0, sticky="w", pady=px(4))
            nf = NumberField(grid, getattr(self.state, attr), lo, hi, unit,
                             lambda v, a=attr: self._commit_number(a, v),
                             bg=P["surface"], fg=P["text"], muted=P["muted"], danger=P["danger"],
                             ui_font=F, width=7, decimals=2, label_name=label)
            nf.grid(row=r, column=1, sticky="w", padx=(px(18), 0), pady=px(4))
            self._number_fields[attr] = nf
        self._number_fields["font_song"].set_enabled(True)
        tk.Label(c, text="歌名过多/过长时会自动缩小歌名字号（最低 3pt）；再放不下会阻止导出。\n"
                         "型号字号自动 = 右下小字字号 × 2.5。",
                 bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w",
                 justify="left", wraplength=px(335)).pack(fill="x", pady=(px(4), px(6)))

        self._separator(c, P["surface"], P["border"], px, 10)

        # colour
        row = tk.Frame(c, bg=P["surface"]); row.pack(fill="x", pady=(0, px(4)))
        tk.Label(row, text="文字颜色", bg=P["surface"], fg=P["text"], font=(F, 10)).pack(side="left")
        self.text_swatch = tk.Label(row, text="  ", bg="#000000", fg="#FFFFFF",
                                    highlightthickness=1, highlightbackground=P["border_strong"],
                                    font=(F, 9))
        self.text_swatch.pack(side="left", padx=(px(16), px(8)), ipady=px(3))
        self.text_hex = tk.Label(row, text="#000000", bg=P["surface"], fg=P["muted"], font=(F, 9))
        self.text_hex.pack(side="left", padx=(0, px(10)))
        ttk.Button(row, text="选择颜色…", command=lambda: self._pick_color("text_color")).pack(side="right")
        self.contrast_label = tk.Label(c, text="", bg=P["surface"], fg=P["muted"], font=(F, 9),
                                       anchor="w", justify="left", wraplength=px(335))
        self.contrast_label.pack(fill="x", pady=(0, px(8)))
        self.auto_color_btn = ttk.Button(c, text="按背景自动选择文字颜色", style="Link.TButton",
                                         command=self._auto_text_color)
        self.auto_color_btn.pack(anchor="w", pady=(0, px(4)))

        self._separator(c, P["surface"], P["border"], px, 8)

        # bottom-right info strings
        tk.Label(c, text="右下角信息（两面共用）", bg=P["surface"], fg=P["text"],
                 font=(F, 11, "bold"), anchor="w").pack(fill="x", pady=(0, px(4)))
        for label, var in (("第一行小字", self.v_type1), ("第二行小字", self.v_type2), ("型号", self.v_model)):
            tk.Label(c, text=label, bg=P["surface"], fg=P["text"], font=(F, 10),
                     anchor="w").pack(fill="x", pady=(px(5), px(2)))
            ttk.Entry(c, textvariable=var).pack(fill="x")
        tk.Label(c, text="这三项也可能自动缩小以留在右下角安全区内；若仍放不下，会自动示意并阻止导出。",
                 bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w", justify="left",
                 wraplength=px(335)).pack(fill="x", pady=(px(6), 0))
        self._separator(c, P["surface"], P["border"], px, 8)
        self._build_preset_controls(c, "text")

    # ------------------------------------------------------------------ background tab
    def _build_background_tab(self):
        P, F, px = self.palette, self.font_family, self.px
        c = self._new_tab("background", "背景")
        self._heading(c, "背景图", "默认是模板的白纸底。可导入专辑封面或自定义图片；支持 JPG / PNG / WebP / TIFF。",
                      bg=P["surface"], fg=P["text"], muted=P["muted"], font_family=F, px=px)

        row = tk.Frame(c, bg=P["surface"]); row.pack(fill="x", pady=(0, px(8)))
        self.bg_thumb_box = tk.Frame(row, bg=P["surface_alt"], width=px(104), height=px(72),
                                     highlightthickness=1, highlightbackground=P["border"])
        self.bg_thumb_box.pack(side="left"); self.bg_thumb_box.pack_propagate(False)
        self.bg_thumb = tk.Label(self.bg_thumb_box, text="未选择", bg=P["surface_alt"],
                                 fg=P["muted"], font=(F, 9))
        self.bg_thumb.place(relx=0.5, rely=0.5, anchor="center")
        info = tk.Frame(row, bg=P["surface"]); info.pack(side="left", fill="x", expand=True, padx=(px(12), 0))
        self.bg_info = tk.Label(info, text="未选择背景图", bg=P["surface"], fg=P["text"],
                                font=(F, 10, "bold"), anchor="w", justify="left",
                                wraplength=px(225))
        self.bg_info.pack(fill="x")
        self.bg_sub = tk.Label(info, text="白纸底 · 无背景", bg=P["surface"], fg=P["muted"],
                               font=(F, 9), anchor="w", justify="left", wraplength=px(225))
        self.bg_sub.pack(fill="x", pady=(px(3), 0))
        row2 = tk.Frame(c, bg=P["surface"]); row2.pack(fill="x", pady=(0, px(8)))
        self.choose_bg_btn = ttk.Button(row2, text="选择图片…", command=self._pick_background)
        self.choose_bg_btn.pack(side="left")
        self.clear_bg_btn = ttk.Button(row2, text="清除背景", command=self._clear_background)
        self.clear_bg_btn.pack(side="left", padx=(px(8), 0))

        self._separator(c, P["surface"], P["border"], px, 10)

        tk.Label(c, text="显示方式", bg=P["surface"], fg=P["text"], font=(F, 10),
                 anchor="w").pack(fill="x", pady=(0, px(3)))
        fitrow = tk.Frame(c, bg=P["surface"]); fitrow.pack(fill="x", pady=(0, px(6)))
        for mode in C.FIT_MODES:
            rb = ttk.Radiobutton(fitrow, text=C.FIT_LABELS[mode], value=mode, variable=self.v_bg_fit,
                                 command=self._on_fit_changed, style="Surface.TRadiobutton")
            rb.pack(side="left", padx=(0, px(12)))
            self._bg_ttk_widgets.append(rb)

        sliders = tk.Frame(c, bg=P["surface"]); sliders.pack(fill="x")
        sliders.grid_columnconfigure(2, weight=1)
        spec = (
            ("bg_x", "X 偏移", -C.BG_LIMIT_MM, C.BG_LIMIT_MM, 0.5, "mm", 1),
            ("bg_y", "Y 偏移", -C.BG_LIMIT_MM, C.BG_LIMIT_MM, 0.5, "mm", 1),
            ("bg_zoom", "缩放", C.BG_ZOOM_MIN, C.BG_ZOOM_MAX, 1.0, "%", 0),
            ("bg_gloss", "背景压暗", C.BG_GLOSS_MIN, C.BG_GLOSS_MAX, 1.0, "%", 0),
        )
        self._slider_spec = spec
        for r, (attr, label, lo, hi, res, unit, decimals) in enumerate(spec):
            tk.Label(sliders, text=label, bg=P["surface"], fg=P["text"], font=(F, 10),
                     anchor="w").grid(row=r, column=0, sticky="w", pady=px(4))
            nf = NumberField(sliders, getattr(self.state, attr), lo, hi, unit,
                             lambda v, a=attr: self._commit_number(a, v),
                             bg=P["surface"], fg=P["text"], muted=P["muted"], danger=P["danger"],
                             ui_font=F, width=6, decimals=decimals, label_name=label)
            nf.grid(row=r, column=1, sticky="w", padx=(px(10), px(6)), pady=px(4))
            self._number_fields[attr] = nf
            self._bg_nfs.append(nf)
            dv = tk.DoubleVar(value=getattr(self.state, attr))
            self._dbl_vars[attr] = dv
            scale = ttk.Scale(sliders, from_=lo, to=hi, variable=dv,
                              command=lambda v, a=attr: self._on_slider(a, v))
            self._bg_scales[attr] = scale
            scale.grid(row=r, column=2, sticky="ew", padx=(px(4), 0), pady=px(4))
            scale.bind("<ButtonPress-1>", self._begin_pointer_edit, add="+")
            scale.bind("<ButtonRelease-1>", self._end_pointer_edit, add="+")
            self._bg_ttk_widgets.append(scale)
        tk.Label(c, text="压暗只作用于背景图，白纸、文字和切割线不受影响。\n"
                         "“适合宽度”100% = 图片宽度铺满含出血画布；偏移以毫米计。\n"
                         "X/Y 的可移动上限会随图片尺寸、显示方式和缩放自动调整。",
                 bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w", justify="left",
                 wraplength=px(335)).pack(fill="x", pady=(px(4), px(6)))
        self.reset_bg_btn = ttk.Button(c, text="重置背景参数", command=self._reset_bg_adjust)
        self.reset_bg_btn.pack(anchor="w")
        self._bg_ttk_widgets.append(self.reset_bg_btn)
        self._bg_note = tk.Label(c, text="", bg=P["surface"], fg=P["muted"], font=(F, 9),
                                 anchor="w", justify="left", wraplength=px(335))
        self._bg_note.pack(fill="x", pady=(px(8), 0))

    # ------------------------------------------------------------------ prepress tab
    def _build_prepress_tab(self):
        P, F, px = self.palette, self.font_family, self.px
        c = self._new_tab("prepress", "印前")
        self._heading(c, "模板规格 · EF60", "以下数值来自你提供的 EF60标签模板.psdt（600 PPI）并与当前输出对齐。",
                      bg=P["surface"], fg=P["text"], muted=P["muted"], font_family=F, px=px)

        facts = tk.Frame(c, bg=P["surface_alt"], highlightthickness=1, highlightbackground=P["border"])
        facts.pack(fill="x", pady=(0, px(8)))
        for i, (k, v) in enumerate((
            ("画布 / 分辨率", f"{C.CW} × {C.CH} px　·　{C.DPI} DPI"),
            ("含出血", "92 × 42 mm"),
            ("成品 / 圆角", "90 × 40 mm　·　R 1 mm"),
            ("中间开孔", "70 × 15.3 mm　·　左上 (11, 17.1) mm"),
            ("字体", "Microsoft YaHei UI Bold"),
        )):
            f = tk.Frame(facts, bg=P["surface_alt"]); f.pack(fill="x", padx=px(12), pady=px(3))
            tk.Label(f, text=k, bg=P["surface_alt"], fg=P["muted"], font=(F, 9),
                     width=12, anchor="w").pack(side="left")
            tk.Label(f, text=v, bg=P["surface_alt"], fg=P["text"], font=(F, 9),
                     anchor="w", justify="left", wraplength=px(215)).pack(
                side="left", fill="x", expand=True)

        self._separator(c, P["surface"], P["border"], px, 10)

        tk.Label(c, text="切割线", bg=P["surface"], fg=P["text"], font=(F, 11, "bold"),
                 anchor="w").pack(fill="x", pady=(0, px(4)))
        ttk.Checkbutton(c, text="绘制并导出切割线（外框 + 开孔虚线）", variable=self.v_cut_enabled,
                        command=self._on_cut_toggle, style="Surface.TCheckbutton").pack(
            anchor="w", pady=(0, px(4)))
        cutcolor = tk.Frame(c, bg=P["surface"]); cutcolor.pack(fill="x", pady=(px(2), px(4)))
        tk.Label(cutcolor, text="切割线颜色", bg=P["surface"], fg=P["text"], font=(F, 10)).pack(side="left")
        self.cut_swatch = tk.Label(cutcolor, text="  ", bg="#000000", fg="#FFFFFF",
                                   highlightthickness=1, highlightbackground=P["border_strong"], font=(F, 9))
        self.cut_swatch.pack(side="left", padx=(px(12), px(8)), ipady=px(3))
        self.cut_hex = tk.Label(cutcolor, text="#000000", bg=P["surface"], fg=P["muted"], font=(F, 9))
        self.cut_hex.pack(side="left", padx=(0, px(10)))
        ttk.Button(cutcolor, text="选择颜色…", style="Small.TButton",
                   command=lambda: self._pick_color("cut_color")).pack(side="right")
        ttk.Button(c, text="按背景自动选择切割线颜色", style="Link.TButton",
                   command=self._auto_cut_color).pack(anchor="w", pady=(0, px(2)))

        cutgrid = tk.Frame(c, bg=P["surface"]); cutgrid.pack(fill="x", pady=(px(4), 0))
        cutgrid.grid_columnconfigure(1, weight=1)
        for r, (attr, label, lo, hi, unit) in enumerate((
            ("cut_dash_mm", "虚线长度", C.MIN_CUT_DASH_MM, C.MAX_CUT_DASH_MM, "mm"),
            ("cut_gap_mm", "虚线间隔", C.MIN_CUT_GAP_MM, C.MAX_CUT_GAP_MM, "mm"),
            ("cut_width_mm", "虚线粗细", C.MIN_CUT_WIDTH_MM, C.MAX_CUT_WIDTH_MM, "mm"),
        )):
            tk.Label(cutgrid, text=label, bg=P["surface"], fg=P["text"], font=(F, 10)).grid(
                row=r, column=0, sticky="w", pady=px(4))
            nf = NumberField(cutgrid, getattr(self.state, attr), lo, hi, unit,
                             lambda v, a=attr: self._commit_number(a, v),
                             bg=P["surface"], fg=P["text"], muted=P["muted"], danger=P["danger"],
                             ui_font=F, width=7, decimals=2, label_name=label)
            nf.grid(row=r, column=1, sticky="w", padx=(px(16), 0), pady=px(4))
            self._number_fields[attr] = nf
        tk.Label(c, text="模板实测约为 0.31 mm 线 / 0.10 mm 间隔；线宽约 0.17 mm（4 px @600 DPI）。\n"
                         "三项都可直接输入后按 Enter 应用；关闭切割线可导出净图。",
                 bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w", justify="left",
                 wraplength=px(335)).pack(fill="x", pady=(px(4), px(6)))

        self._separator(c, P["surface"], P["border"], px, 10)
        tk.Label(c, text="导出安全", bg=P["surface"], fg=P["text"], font=(F, 11, "bold"),
                 anchor="w").pack(fill="x", pady=(0, px(3)))
        tk.Label(c, text="导出前会再次检查两面的文字安全区和背景文件；有溢出或读取错误时会明确提示并阻止导出，不会悄悄生成坏稿。",
                 bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w", justify="left",
                 wraplength=px(335)).pack(fill="x", pady=(0, px(6)))
        ttk.Button(c, text="恢复模板默认切割线", style="Small.TButton",
                   command=self._reset_cut_defaults).pack(anchor="w")
        self._separator(c, P["surface"], P["border"], px, 10)
        self._build_preset_controls(c, "cut")

    # ------------------------------------------------------------------ presets
    def _build_preset_controls(self, parent, kind: str):
        P, F, px = self.palette, self.font_family, self.px
        if kind == "text":
            title = "右下角小字预设"
            hint = "一键套用字号、两行小字和型号；修改后可“新建预设…”或“更新所选”长期保存。"
        else:
            title = "虚线预设"
            hint = "一键套用线长、间隔、粗细、颜色与切割线开关；常用刀模可长期保存。"
        card = tk.Frame(parent, bg=P["surface_alt"], highlightthickness=1,
                        highlightbackground=P["border"])
        card.pack(fill="x", pady=(0, px(4)))
        body = tk.Frame(card, bg=P["surface_alt"])
        body.pack(fill="x", padx=px(11), pady=px(9))
        tk.Label(body, text=title, bg=P["surface_alt"], fg=P["text"],
                 font=(F, 10, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text=hint, bg=P["surface_alt"], fg=P["muted"], font=(F, 9),
                 anchor="w", justify="left", wraplength=px(305)).pack(fill="x", pady=(px(2), px(6)))
        row = tk.Frame(body, bg=P["surface_alt"]); row.pack(fill="x")
        var = self.v_text_preset if kind == "text" else self.v_cut_preset
        combo = ttk.Combobox(row, textvariable=var, state="readonly", values=[], height=10)
        combo.pack(side="left", fill="x", expand=True)
        combo.bind("<<ComboboxSelected>>", lambda e, k=kind: self._update_preset_info(k))
        # A wheel over a combobox normally cycles its value (and would make the
        # inspector seem unscrollable when the pointer crosses the preset bar).
        # Route it to the surrounding inspector instead. Widget binding runs
        # before the class binding, so returning "break" also stops the cycle.
        combo.bind("<MouseWheel>", self._wheel_router._on_wheel, add="+")
        ttk.Button(row, text="应用", style="Small.TButton",
                   command=lambda k=kind: self._preset_apply(k)).pack(side="left", padx=(px(6), 0))
        row2 = tk.Frame(body, bg=P["surface_alt"]); row2.pack(fill="x", pady=(px(6), 0))
        ttk.Button(row2, text="新建预设…", style="Small.TButton",
                   command=lambda k=kind: self._preset_create(k)).pack(side="left", padx=(0, px(5)))
        ttk.Button(row2, text="更新所选", style="Small.TButton",
                   command=lambda k=kind: self._preset_update(k)).pack(side="left", padx=(0, px(5)))
        ttk.Button(row2, text="删除", style="Small.TButton",
                   command=lambda k=kind: self._preset_delete(k)).pack(side="left")
        info = tk.Label(body, text="", bg=P["surface_alt"], fg=P["muted"], font=(F, 9),
                        anchor="w", justify="left", wraplength=px(305))
        info.pack(fill="x", pady=(px(6), 0))
        tk.Label(body, text="保存到 presets/presets.json（可手动编辑）",
                 bg=P["surface_alt"], fg=P["subtle"], font=(F, 8), anchor="w",
                 justify="left", wraplength=px(305)).pack(fill="x", pady=(px(3), 0))
        self._preset_widgets[kind] = {"var": var, "combo": combo, "info": info, "last_info": None}

    def _preset_fields(self, kind: str) -> dict:
        return text_fields_from_state(self.state) if kind == "text" else cut_fields_from_state(self.state)

    def _selected_preset(self, kind: str) -> dict | None:
        w = self._preset_widgets.get(kind)
        if not w:
            return None
        name = w["var"].get()
        if not name:
            return None
        return self.preset_store.find_by_name(kind, name)

    def _refresh_preset_controls(self, kind: str, select_id: str | None = None):
        w = self._preset_widgets.get(kind)
        if not w:
            return
        entries = self.preset_store.entries(kind)
        names = [e["name"] for e in entries]
        try:
            w["combo"].configure(values=names)
        except tk.TclError:
            return
        if select_id:
            entry = self.preset_store.find(kind, select_id)
            w["var"].set(entry["name"] if entry else (names[0] if names else ""))
        elif w["var"].get() not in names:
            w["var"].set(names[0] if names else "")
        self._update_preset_info(kind)

    @staticmethod
    def _preset_detail(kind: str, entry: dict) -> str:
        if kind == "text":
            return (f"{entry.get('model', '')} · 小字 {format_number(entry.get('font_right', 4))} pt\n"
                    f"{entry.get('type1', '')}\n{entry.get('type2', '')}")
        color = entry.get("cut_color", [0, 0, 0])
        try:
            hx = "#%02X%02X%02X" % tuple(int(v) for v in color)
        except Exception:
            hx = "#000000"
        return (f"{'显示' if entry.get('cut_enabled', True) else '不显示'} · 线 {format_number(entry.get('cut_dash_mm', 0), 2)}"
                f" / 隔 {format_number(entry.get('cut_gap_mm', 0), 2)} / 粗 {format_number(entry.get('cut_width_mm', 0), 2)} mm · {hx}")

    def _update_preset_info(self, kind: str):
        w = self._preset_widgets.get(kind)
        if not w:
            return
        p = self._selected_preset(kind)
        if p is None:
            text = "还没有预设；可点“新建预设…”从当前值创建。" if not self.preset_store.entries(kind) else "请选择一个预设。"
            fg = self.palette["muted"]
        else:
            detail = self._preset_detail(kind, p)
            same = self.preset_store.fields_equal(kind, p, self._preset_fields(kind))
            tail = "当前值与此预设一致。" if same else "当前值已改动，可点“更新所选”写入预设，或“新建预设…”另存。"
            text = detail + "\n" + tail
            fg = self.palette["muted"] if same else self.palette["warning"]
        if w.get("last_info") == (text, fg):
            return
        w["last_info"] = (text, fg)
        try:
            w["info"].configure(text=text, fg=fg)
        except tk.TclError:
            pass

    def _update_preset_indicators(self):
        self._update_preset_info("text")
        self._update_preset_info("cut")

    def _unique_preset_name(self, kind: str, base: str) -> str:
        base = (base or "自定义预设").strip() or "自定义预设"
        names = {e["name"].lower() for e in self.preset_store.entries(kind)}
        if base.lower() not in names:
            return base
        for n in range(2, 1000):
            cand = f"{base} {n}"
            if cand.lower() not in names:
                return cand
        return base + " 副本"

    def _preset_apply(self, kind: str):
        p = self._selected_preset(kind)
        if p is None:
            self._set_status("没有可应用的预设，请先新建一个。", "warn")
            return
        self._commit_now()
        self._updating = True
        try:
            if kind == "text":
                self.state.font_right = float(p.get("font_right", C.DEFAULT_FONT_RIGHT))
                self.state.type1 = str(p.get("type1", ""))
                self.state.type2 = str(p.get("type2", ""))
                self.state.model = str(p.get("model", ""))
                self.v_type1.set(self.state.type1); self.v_type2.set(self.state.type2)
                self.v_model.set(self.state.model)
                self._number_fields["font_right"].set_value(self.state.font_right)
            else:
                self.state.cut_enabled = bool(p.get("cut_enabled", True))
                self.state.cut_dash_mm = float(p.get("cut_dash_mm", C.DEFAULT_CUT_DASH_MM))
                self.state.cut_gap_mm = float(p.get("cut_gap_mm", C.DEFAULT_CUT_GAP_MM))
                self.state.cut_width_mm = float(p.get("cut_width_mm", C.DEFAULT_CUT_WIDTH_MM))
                self.state.cut_color = tuple(int(v) for v in p.get("cut_color", [0, 0, 0]))
                self.v_cut_enabled.set(self.state.cut_enabled)
                for attr in ("cut_dash_mm", "cut_gap_mm", "cut_width_mm"):
                    self._number_fields[attr].set_value(getattr(self.state, attr))
                self._update_color_widgets()
        finally:
            self._updating = False
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        self._update_preset_indicators()
        self._set_status(f"已应用预设《{p['name']}》（Ctrl+Z 可撤销）。", "success")

    def _preset_create(self, kind: str):
        fields = self._preset_fields(kind)
        selected = self._selected_preset(kind)
        if kind == "text":
            base = (self.state.model or "").strip() or "右下小字"
            initial = self._unique_preset_name(kind, base)
            title = "新建右下角小字预设"
            heading = "保存当前右下角小字为预设"
            prompt = "给这个预设起一个以后好找的名字（保存在源文件夹的 presets/presets.json）："
            hint = ("将保存：" + self._preset_detail(kind, {**fields}).replace("\n", " · "))
        else:
            base = (selected["name"] + " 副本") if selected else f"自定义虚线 {len(self.preset_store.cut_presets) + 1}"
            initial = self._unique_preset_name(kind, base)
            title = "新建虚线预设"
            heading = "保存当前虚线参数为预设"
            prompt = "给这个预设起一个以后好找的名字（保存在源文件夹的 presets/presets.json）："
            hint = "将保存：" + self._preset_detail(kind, fields)
        name = ask_text_dialog(self, title, heading, prompt, initial=initial, hint=hint)
        if not name:
            return
        try:
            entry = self.preset_store.add(kind, name, fields)
        except PresetError as exc:
            messagebox.showwarning("无法保存预设", str(exc), parent=self.root)
            return
        self._refresh_preset_controls(kind, entry["id"])
        self._set_status(f"已新建预设《{entry['name']}》，保存在 {self.preset_store.path}（可撤销当前标签改动，预设保留）。", "success")

    def _preset_update(self, kind: str):
        p = self._selected_preset(kind)
        if p is None:
            self._set_status("请先选择一个预设。", "warn")
            return
        fields = self._preset_fields(kind)
        if self.preset_store.fields_equal(kind, p, fields):
            self._set_status(f"当前值已经与预设《{p['name']}》一致，无需更新。", "muted")
            return
        what = "字号/两行小字/型号" if kind == "text" else "虚线长度/间隔/粗细/颜色/开关"
        if not messagebox.askyesno(
            "更新预设",
            f"用当前{what}覆盖预设《{p['name']}》？\n\n这会立即写入 presets/presets.json，以后每次启动都生效；\n当前标签也会保持现在的值。",
            parent=self.root,
        ):
            return
        try:
            entry = self.preset_store.update(kind, p["id"], p["name"], fields)
        except PresetError as exc:
            messagebox.showwarning("无法更新预设", str(exc), parent=self.root)
            return
        self._refresh_preset_controls(kind, entry["id"])
        self._set_status(f"已更新预设《{entry['name']}》并写入 {self.preset_store.path}。", "success")

    def _preset_delete(self, kind: str):
        p = self._selected_preset(kind)
        if p is None:
            self._set_status("请先选择一个预设。", "warn")
            return
        if not messagebox.askyesno(
            "删除预设",
            f"删除预设《{p['name']}》？\n\n只删除这个预设，不改变当前标签的设置。",
            parent=self.root,
        ):
            return
        try:
            self.preset_store.remove(kind, p["id"])
        except PresetError as exc:
            messagebox.showwarning("无法删除预设", str(exc), parent=self.root)
            return
        self._refresh_preset_controls(kind)
        self._set_status(f"已删除预设《{p['name']}》。", "muted")

    # ------------------------------------------------------------------ state plumbing
    def _bind_text_traces(self):
        if self._text_traces_bound:
            return
        self._text_traces_bound = True
        for attr, var in self._text_vars.items():
            var.trace_add("write", lambda *_a, a=attr, v=var: self._on_text_var(a, v))

    def _on_text_var(self, attr, var):
        if self._updating:
            return
        value = var.get()
        if getattr(self.state, attr) == value:
            return
        setattr(self.state, attr, value)
        self._on_state_changed(render_delay=0)

    def _attach_song_var(self, side: str, idx: int, var: tk.StringVar):
        def cb(*_args):
            if self._updating:
                return
            songs = self.state.songs_for(side)
            if idx < len(songs):
                songs[idx] = var.get()
                self._update_song_count(side)
                self._on_state_changed(render_delay=0)
        var.trace_add("write", cb)

    def _on_state_changed(self, *, commit_delay: int = 650, render_delay: int = 16):
        if self._updating:
            return
        # X/Y movement bounds depend on the rendered background size (image
        # pixels, fit mode, zoom). Clamp before scheduling/title updates so a
        # zoom-out that would leave an old offset far outside is corrected in
        # the same undoable change.
        self._update_bg_move_limits()
        self._schedule_render(render_delay)
        self._schedule_commit(commit_delay)
        self._update_title()
        self._update_contrast()
        self._update_bg_controls_enabled()
        self._update_preset_indicators()

    def _schedule_render(self, delay: int = 16):
        if self._render_job is not None:
            try:
                self.root.after_cancel(self._render_job)
            except Exception:
                pass
        self._render_job = self.root.after(delay, self._do_render)

    def _render_now(self):
        if self._render_job is not None:
            try:
                self.root.after_cancel(self._render_job)
            except Exception:
                pass
            self._render_job = None
        self._do_render()

    def _do_render(self):
        self._render_job = None
        w, h = self._preview_width, self._preview_height
        for side in ("A", "B"):
            try:
                if w >= 2 and h >= 2:
                    # Draw at the actual on-screen pixel size. The 600 DPI path
                    # is reserved for export; layout/validation stays 600 DPI.
                    img, layout = self.renderer.render_preview(self.state, side, w, h)
                else:
                    img, layout = self.renderer.render(self.state, side)
            except BackgroundError as exc:
                self._render_errors[side] = str(exc)
                self._update_side_status(side)
                self._show_preview_error_placeholder(side, str(exc))
                continue
            except Exception as exc:  # never let a rendering exception kill the callback silently
                self._render_errors[side] = f"预览渲染失败：{exc}"
                self._update_side_status(side)
                continue
            self._render_errors.pop(side, None)
            self._rendered[side] = img
            self._layouts[side] = layout
            self._display_preview(side, img)
            self._update_side_status(side)
        self._update_history_buttons()
        self._update_title()

    def _show_preview_error_placeholder(self, side, message):
        if side in self._rendered:
            # Keep the last good image but frame it red + warning text in the header.
            self._update_side_status(side)
            return
        cv = self.preview_canvases.get(side)
        if not cv:
            return
        try:
            cv.delete("all")
            self._preview_item_ids[side] = None
            w = self._preview_width or self.px(640); h = self._preview_height or self.px(292)
            cv.create_text(w // 2, h // 2, text="无法预览：" + message, fill=self.palette["danger"],
                           width=max(120, w - self.px(40)), justify="center",
                           font=(self.font_family, 10))
        except tk.TclError:
            pass

    def _side_status(self, side: str):
        """Return (text, kind, border_color). kind = ok|info|warn|danger|muted"""
        P = self.palette
        if side in self._render_errors:
            return "需处理：" + self._render_errors[side], "danger", P["danger_border"]
        layout = self._layouts.get(side)
        if layout is None:
            return "准备中…", "muted", P["border"]
        blockers = layout.blockers()
        if blockers:
            return "需处理：" + "；".join(blockers) + "（导出已阻止）", "danger", P["danger_border"]
        note = layout.fit_note()
        if note:
            return "已自动适配：" + note, "warn", P["warning_border"]
        if not _nonempty([s for s in self.state.songs_for(side)]):
            return "空白面 · 从右侧歌单开始添加或导入歌曲", "muted", P["border"]
        return "排版正常 · 安全区通过", "ok", P["border"]

    def _update_side_status(self, side: str):
        text, kind, border = self._side_status(side)
        colors = {"ok": self.palette["success"], "warn": self.palette["warning"],
                  "danger": self.palette["danger"], "muted": self.palette["muted"],
                  "info": self.palette["primary"]}
        try:
            self._side_status_labels[side].configure(text=text, fg=colors[kind])
            self.preview_cards[side].configure(highlightbackground=border)
        except (tk.TclError, KeyError):
            pass

    def _display_preview(self, side: str, img):
        w, h = self._preview_width, self._preview_height
        if w < 2 or h < 2:
            return
        key = (w, h)
        cached = self._preview_cache.get(side)
        new_photo = False
        if cached and cached[0] == key:
            photo = cached[1]
            # Reuse the Tk image object: PhotoImage.paste updates every canvas
            # item displaying it, avoiding a new Tcl command per keystroke.
            try:
                photo.paste(img)
            except Exception:
                photo = make_preview_photo(img, w, h)
                self._preview_cache[side] = (key, photo)
                new_photo = True
        else:
            photo = make_preview_photo(img, w, h)
            self._preview_cache[side] = (key, photo)
            new_photo = True
        self._preview_photos[side] = photo
        cv = self.preview_canvases[side]
        try:
            item = self._preview_item_ids.get(side)
            if item is None:
                cv.delete("all")
                item = cv.create_image(0, 0, anchor="nw", image=photo)
                self._preview_item_ids[side] = item
            elif new_photo:
                cv.itemconfigure(item, image=photo)
        except tk.TclError:
            pass

    def _on_stage_width(self, _width):
        self._schedule_preview_resize()

    def _schedule_preview_resize(self):
        if self._preview_job is not None:
            try:
                self.root.after_cancel(self._preview_job)
            except Exception:
                pass
        self._preview_job = self.root.after(50, self._apply_preview_size)

    def _after_initial_layout(self):
        self.root.update_idletasks()
        self._apply_preview_size()
        self._schedule_render(0)

    def _apply_preview_size(self):
        self._preview_job = None
        try:
            avail = self.stage_scroll.canvas.winfo_width() - self.stage_scroll.sb.winfo_width() - self.px(20)
        except tk.TclError:
            return
        if avail < self.px(220):
            # window not mapped yet — try again shortly
            try:
                if self.root.winfo_ismapped():
                    self._schedule_preview_resize()
            except tk.TclError:
                pass
            return
        target = min(self.px(PREVIEW_MAX_LOGICAL), max(self.px(240), avail))
        height = max(1, int(round(target * C.CH / C.CW)))
        if target == self._preview_width and height == self._preview_height:
            return
        self._preview_width, self._preview_height = target, height
        for side in ("A", "B"):
            try:
                self.preview_canvases[side].configure(width=target, height=height)
                self._preview_item_ids[side] = None
                self._side_status_labels[side].configure(wraplength=max(self.px(140), target - self.px(110)))
            except tk.TclError:
                return
            if side in self._render_errors and side not in self._rendered:
                self._show_preview_error_placeholder(side, self._render_errors[side])
        # Preview images were rendered for the old pixel size; render again
        # natively at the new size (cheap, no LANCZOS downsample).
        self._schedule_render(0)

    # ------------------------------------------------------------------ history
    def _schedule_commit(self, delay: int = 650):
        if self._commit_job is not None:
            try:
                self.root.after_cancel(self._commit_job)
            except Exception:
                pass
        self._commit_job = self.root.after(delay, self._commit_now)

    def _commit_now(self):
        if self._commit_job is not None:
            try:
                self.root.after_cancel(self._commit_job)
            except Exception:
                pass
            self._commit_job = None
        if self._pointer_editing:
            return
        self.timeline.commit(self.state.to_dict())
        self._update_history_buttons()
        self._update_title()

    def _begin_pointer_edit(self, _event=None):
        if self._pointer_editing:
            return
        self._commit_now()
        self._pointer_editing = True

    def _end_pointer_edit(self, _event=None):
        if not self._pointer_editing:
            return
        self._pointer_editing = False
        self._commit_now()

    def _update_history_buttons(self):
        try:
            self.undo_btn.configure(state="normal" if self.timeline.can_undo else "disabled")
            self.redo_btn.configure(state="normal" if self.timeline.can_redo else "disabled")
        except (tk.TclError, AttributeError):
            pass

    def undo(self):
        if self._pointer_editing:
            self._end_pointer_edit()
        self._commit_now()
        snap = self.timeline.undo()
        if snap is None:
            self._set_status("没有可撤销的操作。", "muted")
            return
        self._apply_state(snap)
        self._set_status("已撤销。", "muted")

    def redo(self):
        if self._pointer_editing:
            self._end_pointer_edit()
        self._commit_now()
        snap = self.timeline.redo()
        if snap is None:
            self._set_status("没有可重做的操作。", "muted")
            return
        self._apply_state(snap)
        self._set_status("已重做。", "muted")

    def _set_status(self, text: str, kind: str = "muted"):
        colors = {"muted": self.palette["muted"], "ok": self.palette["success"],
                  "success": self.palette["success"], "warn": self.palette["warning"],
                  "warning": self.palette["warning"], "error": self.palette["danger"],
                  "danger": self.palette["danger"], "info": self.palette["primary"]}
        try:
            self.status_label.configure(text=text, fg=colors.get(kind, self.palette["muted"]))
        except (tk.TclError, AttributeError):
            pass

    def _update_title(self):
        try:
            name = self.project_base_name()
            dirty = self.state.to_dict() != self.saved_snapshot
            if not dirty and self.saved_path is None and self.state.to_dict() == LabelState().to_dict():
                state_text = "新项目"
            else:
                state_text = "未保存" if dirty else "已保存"
            self.root.title(f"{name}{' *' if dirty else ''} — {APP_NAME}")
            self.project_label.configure(text=f"{name} · {state_text}",
                                         fg=self.palette["warning"] if dirty else self.palette["muted"])
        except (tk.TclError, AttributeError):
            pass

    def project_base_name(self) -> str:
        return project_name_from_path(self.saved_path) if self.saved_path else "未命名标签"

    # ------------------------------------------------------------------ apply state -> widgets
    def _apply_state(self, snap: dict, *, initial: bool = False):
        """Load a snapshot into the widgets (undo/redo/new/open/import)."""
        self.state = LabelState.from_dict(snap)
        st = self.state
        self._updating = True
        try:
            self.v_side_a.set(st.side_a); self.v_side_b.set(st.side_b)
            self.v_type1.set(st.type1); self.v_type2.set(st.type2); self.v_model.set(st.model)
            self.v_bg_fit.set(st.bg_fit)
            self.v_cut_enabled.set(st.cut_enabled)
            self._rebuild_song_rows("A"); self._rebuild_song_rows("B")
            self._update_song_count("A"); self._update_song_count("B")
            for attr, nf in self._number_fields.items():
                try:
                    nf.set_value(float(getattr(st, attr)))
                except (ValueError, TypeError):
                    pass
            for attr, dv in self._dbl_vars.items():
                try:
                    dv.set(float(getattr(st, attr)))
                except Exception:
                    pass
            self._update_color_widgets()
            self._update_bg_info()
            self._update_contrast()
            self._update_bg_move_limits(force=True)
            self._update_bg_controls_enabled()
        finally:
            self._updating = False
        self._update_history_buttons()
        self._update_title()
        self._update_preset_indicators()
        self.renderer.invalidate()
        self._schedule_render(0)
        self.root.after_idle(self._apply_preview_size)

    def _update_color_widgets(self):
        def hx(rgb):
            return "#%02x%02x%02x" % tuple(int(v) for v in rgb)
        st = self.state
        for sw, hx_lbl, rgb in ((getattr(self, "text_swatch", None), getattr(self, "text_hex", None), st.text_color),
                                (getattr(self, "cut_swatch", None), getattr(self, "cut_hex", None), st.cut_color)):
            if sw is None:
                continue
            color = hx(rgb)
            # readable text on swatch
            fg = "#FFFFFF" if contrast_ratio(tuple(rgb), (255, 255, 255)) < 4.5 else "#111827"
            try:
                sw.configure(bg=color, fg=fg)
                hx_lbl.configure(text=color.upper())
            except tk.TclError:
                pass

    def _update_contrast(self):
        label = getattr(self, "contrast_label", None)
        if label is None:
            return
        try:
            if self.state.bg_path:
                label.configure(text="文字压在背景图上：请确认所选文字颜色在实际背景区域足够清晰；可调“背景压暗”。",
                                fg=self.palette["muted"])
            else:
                ratio = contrast_ratio(self.state.text_color, C.PAPER_WHITE)
                if ratio >= 4.5:
                    label.configure(text=f"对白底对比度 {ratio:.1f}:1，清晰可读（AA 标准 ≥ 4.5:1）。",
                                    fg=self.palette["success"])
                else:
                    label.configure(text=f"对白底对比度仅 {ratio:.1f}:1，低于 4.5:1；建议改用更深的文字颜色。",
                                    fg=self.palette["danger"])
        except tk.TclError:
            pass

    def _update_bg_info(self):
        if not hasattr(self, "bg_info"):
            return
        P, F = self.palette, self.font_family
        path = self.state.bg_path
        self._bg_photo = None
        if not path:
            try:
                self.bg_thumb.configure(image="", text="未选择", width=0, height=0)
            except tk.TclError:
                pass
            try:
                self.bg_info.configure(text="未选择背景图", fg=P["text"])
                self.bg_sub.configure(text="白纸底 · 无背景 · 模板默认", fg=P["muted"])
            except tk.TclError:
                pass
            return
        name = "专辑封面" if is_managed_cover(path) else Path(path).name
        try:
            src = self.renderer.background.load_source(path)
            w, h = src.size
            thumb = self.renderer.background.thumbnail(path, (self.px(100), self.px(68)))
            from PIL import ImageTk
            self._bg_photo = ImageTk.PhotoImage(thumb)
            self.bg_thumb.configure(image=self._bg_photo, text="", width=0, height=0)
            self.bg_info.configure(text=name, fg=P["text"])
            self.bg_sub.configure(text=f"{w} × {h} px · {w / max(h,1):.2f} 宽高比", fg=P["muted"])
            self._bg_thumb_failed = False
        except BackgroundError as exc:
            try:
                self.bg_thumb.configure(image="", text="无法读取", width=0, height=0, fg=P["danger"])
                self.bg_info.configure(text=name, fg=P["text"])
                self.bg_sub.configure(text=str(exc), fg=P["danger"])
            except tk.TclError:
                pass
        except tk.TclError:
            pass

    def _update_bg_controls_enabled(self):
        if not hasattr(self, "_bg_nfs"):
            return
        enabled = bool(self.state.bg_path)
        for nf in self._bg_nfs:
            nf.set_enabled(enabled)
        for w in self._bg_ttk_widgets:
            try:
                w.state(["!disabled"] if enabled else ["disabled"])
            except (tk.TclError, AttributeError):
                pass
        try:
            self.clear_bg_btn.state(["!disabled"] if enabled else ["disabled"])
        except (tk.TclError, AttributeError):
            pass

    def _update_bg_move_limits(self, *, force: bool = False) -> bool:
        """Recompute dynamic ±X/±Y bounds and apply them to slider/fields.

        Bounds are the offsets at which the scaled image just leaves the
        canvas completely. They are symmetric around the default centred
        position and depend on the source pixels, fit mode and zoom. Returns
        True when an existing X/Y offset had to be clamped into the new range.
        """
        if not hasattr(self, "_bg_scales"):
            return False
        st = self.state
        path = st.bg_path
        key = (path, str(st.bg_fit), round(float(st.bg_zoom), 6))
        if not force and key == self._bg_limits_key and self._bg_move_limits is not None:
            return False
        limits = None
        if path:
            try:
                limits = self.renderer.background.offset_limits_mm(path, st.bg_fit, st.bg_zoom)
            except BackgroundError:
                limits = None
        if limits is None:
            # No readable image: keep the old controls usable while disabled,
            # and never discard a loaded offset just because the file is missing.
            xlim = max(C.BG_LIMIT_MM, abs(float(st.bg_x)) + 0.1)
            ylim = max(C.BG_LIMIT_MM, abs(float(st.bg_y)) + 0.1)
        else:
            xlim, ylim = limits
        changed = False
        if limits is not None:
            for attr, lim in (("bg_x", xlim), ("bg_y", ylim)):
                val = float(getattr(st, attr))
                new = max(-lim, min(lim, val))
                if abs(new - val) > 1e-12:
                    setattr(st, attr, float(new))
                    changed = True
        self._bg_move_limits = (xlim, ylim)
        self._bg_limits_key = key if limits is not None else None
        was_updating = self._updating
        self._updating = True
        try:
            for attr, lim in (("bg_x", xlim), ("bg_y", ylim)):
                nf = self._number_fields.get(attr)
                if nf is not None:
                    nf.set_bounds(-lim, lim)
                    nf.set_value(float(getattr(st, attr)))
                scale = self._bg_scales.get(attr)
                if scale is not None:
                    try:
                        scale.configure(from_=-lim, to=lim)
                    except tk.TclError:
                        pass
                dv = self._dbl_vars.get(attr)
                if dv is not None:
                    try:
                        dv.set(float(getattr(st, attr)))
                    except tk.TclError:
                        pass
            note = getattr(self, "_bg_note", None)
            if note is not None:
                if path is None:
                    text = "选择背景图后，可移动到图片刚好完全离开画布；X/Y 上限按图片尺寸、显示方式与缩放自动计算。"
                    fg = self.palette["muted"]
                elif limits is None:
                    text = "背景图不可读取，暂时无法计算移动上限；修正或重新选择图片后自动恢复。"
                    fg = self.palette["danger"]
                else:
                    text = (f"当前移动上限：X ±{format_number(xlim, 1)} mm，Y ±{format_number(ylim, 1)} mm。\n"
                            "到达上限时图片刚好完全移出画布；改变缩放或显示方式会自动重算。")
                    fg = self.palette["muted"]
                note.configure(text=text, fg=fg)
        finally:
            self._updating = was_updating
        return changed

    # ------------------------------------------------------------------ numbers / colors
    def _commit_number(self, attr: str, value: float):
        if self._updating:
            return
        self._commit_now()
        setattr(self.state, attr, float(value))
        if attr in self._dbl_vars:
            try:
                self._updating = True
                self._dbl_vars[attr].set(float(value))
            finally:
                self._updating = False
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        nf = self._number_fields.get(attr)
        if nf:
            nf.last_valid = float(value)

    def _on_slider(self, attr: str, raw_value):
        if self._updating:
            return
        val = float(raw_value)
        res = next((r for a, _l, _lo, _hi, r, _u, _d in self._slider_spec if a == attr), 1.0)
        if attr in ("bg_x", "bg_y") and self._bg_move_limits is not None:
            # The exact limit may not be a multiple of the 0.5 mm slider
            # resolution. Keep it reachable: hitting the scale end must let
            # the image clear the canvas, not snap back 0.1 mm short.
            lim = self._bg_move_limits[0 if attr == "bg_x" else 1]
            if abs(val - lim) < 1e-4:
                val = lim
            elif abs(val + lim) < 1e-4:
                val = -lim
            else:
                val = max(-lim, min(lim, round(val / res) * res))
        else:
            # snap to the resolution shown in the UI
            val = round(val / res) * res
        if abs(getattr(self.state, attr) - val) < 1e-9:
            return
        setattr(self.state, attr, float(val))
        nf = self._number_fields.get(attr)
        if nf is not None:
            nf.set_value(val, clear_error=False)
        if attr == "bg_zoom":
            # Resized image => new movement range; state offsets may be clamped.
            self._update_bg_move_limits()
        self._schedule_render(16)
        self._schedule_commit(650)
        self._update_title()

    def _on_fit_changed(self):
        if self._updating:
            return
        self._commit_now()
        self.state.bg_fit = self.v_bg_fit.get()
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()

    def _on_cut_toggle(self):
        if self._updating:
            return
        self._commit_now()
        self.state.cut_enabled = bool(self.v_cut_enabled.get())
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()

    def _reset_cut_defaults(self):
        self._commit_now()
        self.state.cut_dash_mm = C.DEFAULT_CUT_DASH_MM
        self.state.cut_gap_mm = C.DEFAULT_CUT_GAP_MM
        self.state.cut_width_mm = C.DEFAULT_CUT_WIDTH_MM
        self._number_fields["cut_dash_mm"].set_value(self.state.cut_dash_mm)
        self._number_fields["cut_gap_mm"].set_value(self.state.cut_gap_mm)
        self._number_fields["cut_width_mm"].set_value(self.state.cut_width_mm)
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        self._set_status("切割线虚线参数已恢复为模板实测默认值。", "muted")

    def _pick_color(self, attr: str):
        self._commit_now()
        current = getattr(self.state, attr)
        hexcolor = "#%02x%02x%02x" % tuple(int(v) for v in current)
        title = "选择文字颜色" if attr == "text_color" else "选择切割线颜色"
        rgb, _hex = colorchooser.askcolor(color=hexcolor, title=title, parent=self.root)
        if not rgb:
            return
        setattr(self.state, attr, tuple(int(round(v)) for v in rgb))
        self._update_color_widgets()
        self._update_contrast()
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()

    def _suggest_text_color(self) -> tuple[int, int, int] | None:
        """Choose black/white with the higher contrast against the actual base.

        For a plain paper project this is simply black on white.  With a
        background image we sample the current composite (fit, zoom, offset and
        gloss included) so the suggestion follows what is really under the ink.
        """
        if not self.state.bg_path:
            return C.INK_BLACK
        try:
            base = self.renderer.background.get_layer(
                self.state.bg_path, self.state.bg_fit, self.state.bg_zoom,
                self.state.bg_x, self.state.bg_y, self.state.bg_gloss, (C.CW, C.CH))
            sample = base.crop((C.OUT_X, C.OUT_Y, C.OUT_X + C.OUT_W, C.OUT_Y + C.OUT_H)).resize((96, 48))
            pixels = list(sample.getdata())
        except BackgroundError:
            return None
        except Exception:
            return None
        if not pixels:
            return C.INK_BLACK
        # Average in linear-light space: more stable than averaging sRGB bytes.
        avg_lum = sum(relative_luminance(p) for p in pixels) / len(pixels)
        contrast_black = (avg_lum + 0.05) / 0.05
        contrast_white = 1.05 / (avg_lum + 0.05)
        return (255, 255, 255) if contrast_white > contrast_black else (0, 0, 0)

    def _auto_text_color(self):
        self._commit_now()
        suggested = self._suggest_text_color()
        if suggested is None:
            self._set_status("背景图无法读取，暂时不能自动选色。", "warn")
            return
        if tuple(self.state.text_color) == tuple(suggested):
            self._set_status("当前文字颜色已经适合当前底色。", "muted")
            return
        self.state.text_color = tuple(suggested)
        self._update_color_widgets()
        self._update_contrast()
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        name = "白色" if suggested == (255, 255, 255) else "黑色"
        self._set_status(f"已按当前背景的平均亮度选择{name}文字（可继续手动改色）。", "muted")

    def _auto_cut_color(self):
        self._commit_now()
        suggested = self._suggest_text_color()
        if suggested is None:
            self._set_status("背景图无法读取，暂时不能自动选色。", "warn")
            return
        if tuple(self.state.cut_color) == tuple(suggested):
            self._set_status("当前切割线颜色已经适合底色。", "muted")
            return
        self.state.cut_color = tuple(suggested)
        self._update_color_widgets()
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        name = "白色" if suggested == (255, 255, 255) else "黑色"
        self._set_status(f"已按当前背景的平均亮度选择{name}切割线（可继续手动改色）。", "muted")

    # ------------------------------------------------------------------ background actions
    def _pick_background(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="选择背景图片",
            filetypes=[("图片文件", "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff"),
                       ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            self.renderer.background.load_source(path)
        except BackgroundError as exc:
            messagebox.showerror("无法使用这张图片", str(exc), parent=self.root)
            return
        self._commit_now()
        self.state.bg_path = path
        # A freshly chosen background always starts from neutral, fitted values.
        self.state.bg_x = 0.0; self.state.bg_y = 0.0
        self.state.bg_zoom = 100.0; self.state.bg_gloss = 0.0; self.state.bg_fit = "width"
        self._bg_limits_key = None   # re-selecting the same path may mean a new image file
        self._updating = True
        try:
            self.v_bg_fit.set("width")
            for attr in ("bg_x", "bg_y", "bg_zoom", "bg_gloss"):
                self._number_fields[attr].set_value(getattr(self.state, attr))
                self._dbl_vars[attr].set(getattr(self.state, attr))
        finally:
            self._updating = False
        self._update_bg_info()
        self._update_bg_controls_enabled()
        self._update_contrast()
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        self._set_status("已选择背景图并重置位置/缩放；可撤销。", "muted")

    def _clear_background(self):
        if not self.state.bg_path:
            return
        self._commit_now()
        self.state.bg_path = None
        self.state.bg_x = 0.0; self.state.bg_y = 0.0; self.state.bg_zoom = 100.0
        self.state.bg_gloss = 0.0; self.state.bg_fit = "width"
        self._updating = True
        try:
            self.v_bg_fit.set("width")
            for attr in ("bg_x", "bg_y", "bg_zoom", "bg_gloss"):
                self._number_fields[attr].set_value(getattr(self.state, attr))
                self._dbl_vars[attr].set(getattr(self.state, attr))
        finally:
            self._updating = False
        self._update_bg_info(); self._update_bg_controls_enabled(); self._update_contrast()
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        self._set_status("已清除背景，恢复模板白纸底。", "muted")

    def _reset_bg_adjust(self):
        if not self.state.bg_path:
            return
        self._commit_now()
        self.state.bg_x = 0.0; self.state.bg_y = 0.0; self.state.bg_zoom = 100.0
        self.state.bg_gloss = 0.0; self.state.bg_fit = "width"
        self._updating = True
        try:
            self.v_bg_fit.set("width")
            for attr in ("bg_x", "bg_y", "bg_zoom", "bg_gloss"):
                self._number_fields[attr].set_value(getattr(self.state, attr))
                self._dbl_vars[attr].set(getattr(self.state, attr))
        finally:
            self._updating = False
        self._on_state_changed(commit_delay=0, render_delay=0)
        self._commit_now()
        self._set_status("背景位置、缩放、压暗与显示方式已重置。", "muted")

    # ------------------------------------------------------------------ song rows
    def _rebuild_song_rows(self, side: str):
        host = self._song_hosts[side]
        for row in self._rows[side]:
            try:
                row["frame"].destroy()
            except tk.TclError:
                pass
        self._rows[side] = []
        self._song_vars[side] = []
        songs = self.state.songs_for(side)
        P, F, px = self.palette, self.font_family, self.px
        for i, name in enumerate(songs):
            self._create_song_row(side, i, str(name))

    def _create_song_row(self, side: str, idx: int, name: str):
        P, F, px = self.palette, self.font_family, self.px
        host = self._song_hosts[side]
        row = tk.Frame(host, bg=P["surface"])
        row.pack(fill="x", pady=px(2))
        drag = tk.Label(row, text=f"≡ {idx + 1:02d}", bg=P["surface"], fg=P["subtle"],
                        font=(F, 10), width=5, anchor="w", cursor="fleur")
        drag.pack(side="left", padx=(0, px(3)))
        var = tk.StringVar(value=name)
        self._song_vars[side].append(var)
        self._attach_song_var(side, idx, var)
        entry = ttk.Entry(row, textvariable=var)
        entry.pack(side="left", fill="x", expand=True)
        delete_btn = ttk.Button(row, text="×", style="Icon.TButton",
                                command=lambda s=side, j=idx: self._delete_song(s, j))
        delete_btn.pack(side="left", padx=(px(3), 0))
        info = {"frame": row, "drag": drag, "var": var, "entry": entry, "idx": idx}
        self._rows[side].append(info)
        for w in (drag,):
            w.bind("<ButtonPress-1>", lambda e, s=side, j=idx: self._song_press(e, s, j))
            w.bind("<B1-Motion>", lambda e, s=side, j=idx: self._song_motion(e, s, j))
            w.bind("<ButtonRelease-1>", lambda e, s=side, j=idx: self._song_release(e, s, j))
            w.bind("<Button-3>", lambda e, s=side, j=idx: self._show_song_menu(e, s, j))
            w.bind("<Shift-F10>", lambda e, s=side, j=idx: self._show_song_menu(e, s, j))
        entry.bind("<Button-3>", lambda e, s=side, j=idx: self._show_song_menu(e, s, j))
        entry.bind("<Shift-F10>", lambda e, s=side, j=idx: self._show_song_menu(e, s, j))
        entry.bind("<Alt-Up>", lambda e, s=side, j=idx: self._kb_move(e, s, j, "up"))
        entry.bind("<Alt-Down>", lambda e, s=side, j=idx: self._kb_move(e, s, j, "down"))
        entry.bind("<Alt-Left>", lambda e, s=side, j=idx: self._kb_move(e, s, j, "other"))
        entry.bind("<Alt-Right>", lambda e, s=side, j=idx: self._kb_move(e, s, j, "other"))

    def _update_song_count(self, side: str):
        lbl = self._song_count_labels.get(side)
        if lbl is None:
            return
        try:
            total = len(self.state.songs_for(side))
            filled = sum(1 for s in self.state.songs_for(side) if s.strip())
            lbl.configure(text=f"{filled} 首／{total} 行")
        except tk.TclError:
            pass

    def _focus_row(self, side: str, idx: int):
        rows = self._rows.get(side, [])
        if 0 <= idx < len(rows):
            try:
                entry = rows[idx]["entry"]
                entry.focus_set()
                entry.icursor("end")
                self._right_scrolls["playlist"].scroll_to_widget(entry)
            except tk.TclError:
                pass

    def _add_song(self, side: str):
        if self._updating:
            return
        self._commit_now()
        self.state.songs_for(side).append("")
        self._rebuild_song_rows(side)
        self._update_song_count(side)
        new_idx = len(self.state.songs_for(side)) - 1
        self._on_state_changed()
        self._commit_now()
        self.root.after(0, lambda s=side, i=new_idx: self._focus_row(s, i))

    def _delete_song(self, side: str, idx: int):
        if self._updating:
            return
        songs = self.state.songs_for(side)
        if not (0 <= idx < len(songs)):
            return
        self._commit_now()
        songs.pop(idx)
        self._rebuild_song_rows(side)
        self._update_song_count(side)
        self._on_state_changed()
        self._commit_now()
        if songs:
            self.root.after(0, lambda s=side, i=min(idx, len(songs) - 1): self._focus_row(s, i))

    def _move_song(self, src_side: str, src_idx: int, target_side: str, target_idx: int,
                   *, commit: bool = True):
        songs_src = self.state.songs_for(src_side)
        if not (0 <= src_idx < len(songs_src)):
            return
        if commit:
            self._commit_now()
        value = songs_src.pop(src_idx)
        if target_side == src_side and target_idx > src_idx:
            target_idx -= 1
        target_songs = self.state.songs_for(target_side)
        target_idx = max(0, min(target_idx, len(target_songs)))
        target_songs.insert(target_idx, value)
        self._rebuild_song_rows("A"); self._rebuild_song_rows("B")
        self._update_song_count("A"); self._update_song_count("B")
        self._on_state_changed()
        self._commit_now()
        self.root.after(0, lambda s=target_side, i=target_idx: self._focus_row(s, i))

    def _kb_move(self, event, side: str, idx: int, direction: str):
        if direction == "up":
            if idx > 0:
                self._move_song(side, idx, side, idx - 1)
        elif direction == "down":
            if idx < len(self.state.songs_for(side)) - 1:
                self._move_song(side, idx, side, idx + 2)
        else:
            other = "B" if side == "A" else "A"
            self._move_song(side, idx, other, len(self.state.songs_for(other)))
        return "break"

    def _show_song_menu(self, event, side: str, idx: int):
        try:
            menu = tk.Menu(self.root, tearoff=0)
            other = "B" if side == "A" else "A"
            menu.add_command(label="上移", command=lambda: self._move_song(side, idx, side, idx - 1) if idx > 0 else None)
            menu.add_command(label="下移", command=lambda: self._move_song(side, idx, side, min(idx + 2, len(self.state.songs_for(side)))) if idx < len(self.state.songs_for(side)) - 1 else None)
            menu.add_command(label=f"移到 {other} 面末尾", command=lambda: self._move_song(side, idx, other, len(self.state.songs_for(other))))
            menu.add_separator()
            menu.add_command(label="删除这一行", command=lambda: self._delete_song(side, idx))
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass

    # ---- drag & drop ----
    def _song_press(self, event, side: str, idx: int):
        if self._updating or self._drag is not None:
            return
        self._begin_pointer_edit()
        self._drag = (side, idx)
        self._drag_pointer = (event.x_root, event.y_root)
        value = self.state.songs_for(side)[idx] if idx < len(self.state.songs_for(side)) else ""
        self._float_label = tk.Label(self.root, text=value or "（空行）", bg="#FFF4CC", fg=self.palette["text"],
                                     relief="solid", bd=1, padx=self.px(8), pady=self.px(3),
                                     font=(self.font_family, 10))
        self._float_label.place(x=event.x_root - self.root.winfo_rootx() + self.px(12),
                                y=event.y_root - self.root.winfo_rooty() - self.px(24))
        self._float_label.lift()

    def _song_motion(self, event, side: str, idx: int):
        if not self._drag:
            return
        self._drag_pointer = (event.x_root, event.y_root)
        if self._float_label:
            self._float_label.place(x=event.x_root - self.root.winfo_rootx() + self.px(12),
                                    y=event.y_root - self.root.winfo_rooty() - self.px(24))
            self._float_label.lift()
        self._update_drop_target_from_pointer()
        if self._drag_scroll_job is None:
            self._drag_scroll_job = self.root.after(60, self._drag_autoscroll)

    def _update_drop_target_from_pointer(self):
        if not self._drag or not self._drag_pointer:
            return
        x, y = self._drag_pointer
        side = self._find_target_side(x, y)
        if side is None:
            self._hide_drop_indicator()
            return
        tidx = self._row_index_at(side, y)
        self._show_drop_indicator(side, tidx)

    def _find_target_side(self, x_root, y_root):
        for s in ("A", "B"):
            sec = self._song_sections.get(s)
            if sec is None:
                continue
            try:
                sx, sy = sec.winfo_rootx(), sec.winfo_rooty()
                sw, sh = sec.winfo_width(), sec.winfo_height()
                if sx <= x_root <= sx + sw and sy <= y_root <= sy + sh:
                    return s
            except tk.TclError:
                pass
        return None

    def _row_index_at(self, side: str, y_root: int) -> int:
        rows = self._rows[side]
        for i, row in enumerate(rows):
            try:
                f = row["frame"]
                ry, rh = f.winfo_rooty(), f.winfo_height()
            except tk.TclError:
                continue
            if y_root < ry + rh // 2:
                return i
            if y_root <= ry + rh:
                return i + 1
        return len(rows)

    def _show_drop_indicator(self, side: str, tidx: int):
        self._hide_drop_indicator(keep=side)
        rows = self._rows[side]
        host = self._song_hosts[side]
        if tidx < len(rows):
            y = rows[tidx]["frame"].winfo_y()
        elif rows:
            last = rows[-1]["frame"]
            y = last.winfo_y() + last.winfo_height()
        else:
            y = 0
        ind = self._drop_indicator[side]
        ind.place(x=0, y=max(0, y - self.px(1)), width=max(20, host.winfo_width()), height=max(2, self.px(2)))
        ind.lift()

    def _hide_drop_indicator(self, keep: str | None = None):
        for s, ind in self._drop_indicator.items():
            if s == keep:
                continue
            try:
                ind.place_forget()
            except tk.TclError:
                pass

    def _drag_autoscroll(self):
        self._drag_scroll_job = None
        if not self._drag or not self._drag_pointer:
            return
        x, y = self._drag_pointer
        try:
            cv = self._right_scrolls["playlist"].canvas
            top = cv.winfo_rooty(); bottom = top + cv.winfo_height()
            left = cv.winfo_rootx(); right = left + cv.winfo_width()
        except (tk.TclError, KeyError):
            return
        threshold = self.px(46)
        moved = False
        if left <= x <= right:
            if top <= y <= top + threshold:
                cv.yview_scroll(-1, "units"); moved = True
            elif bottom - threshold <= y <= bottom:
                cv.yview_scroll(1, "units"); moved = True
        if moved:
            self._update_drop_target_from_pointer()
            self._drag_scroll_job = self.root.after(60, self._drag_autoscroll)

    def _song_release(self, event, side: str, idx: int):
        if self._drag_scroll_job is not None:
            try:
                self.root.after_cancel(self._drag_scroll_job)
            except Exception:
                pass
            self._drag_scroll_job = None
        if self._float_label is not None:
            try:
                self._float_label.destroy()
            except tk.TclError:
                pass
            self._float_label = None
        self._hide_drop_indicator()
        if not self._drag:
            self._end_pointer_edit()
            return
        src_side, src_idx = self._drag
        self._drag = None
        self._drag_pointer = None
        # use the release position from the event (the last motion may be stale)
        tx, ty = event.x_root, event.y_root
        target_side = self._find_target_side(tx, ty)
        if target_side is None:
            self._end_pointer_edit()
            return
        tidx = self._row_index_at(target_side, ty)
        self._pointer_editing = False
        # source state is still unchanged; move_song flushes history itself
        self._move_song(src_side, src_idx, target_side, tidx, commit=True)
        self._end_pointer_edit()

    # ------------------------------------------------------------------ export helpers
    def export_blockers(self, sides: list[str]) -> list[str]:
        """Text safety + background problems for chosen sides, in user language."""
        issues: list[str] = []
        bg_checked = False
        for side in sides:
            try:
                if self.state.bg_path and not bg_checked:
                    self.renderer.background.load_source(self.state.bg_path)
                    bg_checked = True
            except BackgroundError as exc:
                msg = str(exc)
                if msg not in issues:
                    issues.append(msg)
                bg_checked = True
                continue
            lay = self._layouts.get(side) or build_layout(self.state, side)
            for b in lay.blockers():
                msg = f"{side} 面：{b}"
                if msg not in issues:
                    issues.append(msg)
        return issues

    def prepare_export_images(self, sides: list[str]) -> dict:
        images = {}
        for side in sides:
            img, _lay = self.renderer.render(self.state, side)
            images[side] = img
        return images

    def after_export_success(self, written: list[str]):
        names = "\n".join("• " + Path(p).name for p in written)
        self._set_status(f"已导出 {len(written)} 个文件。", "success")
        ans = messagebox.askyesno("导出完成", f"已导出：\n\n{names}\n\n是否打开所在文件夹？", parent=self.root)
        if ans:
            folder = str(Path(written[0]).parent) if written else "."
            self._open_folder(folder)

    def _open_folder(self, folder: str):
        try:
            if sys.platform.startswith("win"):
                os.startfile(folder)
            elif sys.platform == "darwin":
                import subprocess
                subprocess.Popen(["open", folder])
            else:
                import subprocess
                subprocess.Popen(["xdg-open", folder])
        except Exception:
            pass

    def open_export_dialog(self):
        ExportDialog(self, initial_side="A+B")

    # ------------------------------------------------------------------ project files
    def new_project(self):
        if self._pointer_editing:
            self._end_pointer_edit()
        self._commit_now()
        if not self._confirm_discard():
            return
        self._commit_now()
        self.state = LabelState()
        self.timeline.reset(self.state.to_dict())
        self.saved_path = None
        self.saved_snapshot = self.state.to_dict()
        self.renderer.invalidate()
        self._apply_state(self.state.to_dict())
        self._set_status("已新建空白项目（未保存）。", "muted")

    def open_project(self):
        if self._pointer_editing:
            self._end_pointer_edit()
        self._commit_now()
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="打开磁带标签工程",
            filetypes=[("磁带标签工程", "*.tapelabel.json *.json"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            state = load_project_file(path)
        except ProjectError as exc:
            messagebox.showerror("无法打开工程", str(exc), parent=self.root)
            return
        except Exception as exc:
            messagebox.showerror("无法打开工程", f"读取工程时发生错误：{exc}", parent=self.root)
            return
        self.state = state
        self.timeline.reset(state.to_dict())
        self.saved_path = str(Path(path).resolve())
        self.saved_snapshot = state.to_dict()
        self.renderer.invalidate()
        self._apply_state(state.to_dict(), initial=True)
        self._set_status(f"已打开工程：{Path(path).name}", "muted")
        if state.bg_path and not os.path.isfile(state.bg_path):
            messagebox.showwarning("背景图缺失", "工程引用的背景图文件不存在；文字与版式已载入，请重新选择背景图。",
                                   parent=self.root)

    def save_project(self, as_new: bool = False) -> bool:
        if self._pointer_editing:
            self._end_pointer_edit()
        self._commit_now()
        path = self.saved_path
        if as_new or not path:
            initialdir = str(Path(self.saved_path).parent) if self.saved_path else str(Path.home())
            initialfile = self.project_base_name() + C.PROJECT_EXTENSION
            path = filedialog.asksaveasfilename(
                parent=self.root, title="保存磁带标签工程",
                initialdir=initialdir, initialfile=initialfile,
                defaultextension=C.PROJECT_EXTENSION,
                filetypes=[("磁带标签工程", "*.tapelabel.json"), ("所有文件", "*.*")],
            )
            if not path:
                return False
            if not path.lower().endswith(".json"):
                path = path + C.PROJECT_EXTENSION
        try:
            warnings = save_project_file(path, self.state)
        except ProjectError as exc:
            messagebox.showerror("保存失败", str(exc), parent=self.root)
            return False
        except Exception as exc:
            messagebox.showerror("保存失败", f"保存工程时发生错误：{exc}", parent=self.root)
            return False
        self.saved_path = str(Path(path).resolve())
        self.saved_snapshot = self.state.to_dict()
        self._update_title()
        self._set_status(f"已保存：{Path(path).name}", "success")
        if warnings:
            messagebox.showwarning("已保存工程（有提示）", "\n".join(warnings), parent=self.root)
        return True

    def _confirm_discard(self) -> bool:
        if self.state.to_dict() == self.saved_snapshot:
            return True
        ans = messagebox.askyesnocancel(
            "有未保存的更改",
            f"“{self.project_base_name()}”有未保存的更改。\n\n是否先保存？",
            parent=self.root,
        )
        if ans is None:
            return False
        if ans:
            return self.save_project(False)
        return True

    def _on_close(self):
        if self._closed:
            return
        if self._pointer_editing:
            self._end_pointer_edit()
        self._commit_now()
        if not self._confirm_discard():
            return
        self._closed = True
        for job in (self._render_job, self._commit_job, self._preview_job, self._drag_scroll_job):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except Exception:
                    pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ MusicBrainz
    def open_musicbrainz_dialog(self):
        if self._mb_dialog is not None:
            try:
                if self._mb_dialog.dlg.winfo_exists():
                    self._mb_dialog.dlg.lift()
                    self._mb_dialog.dlg.focus_set()
                    return
            except tk.TclError:
                self._mb_dialog = None
        self._mb_dialog = MusicBrainzDialog(self)

    def apply_musicbrainz_import(self, a_titles: list[str], b_titles: list[str],
                                 cover_path: str | None) -> str:
        """Called on the main thread by the MusicBrainz dialog after confirmation."""
        self._commit_now()
        self.state.songs_a = [str(x) for x in a_titles]
        self.state.songs_b = [str(x) for x in b_titles]
        if cover_path:
            self.state.bg_path = cover_path
            self.state.bg_x = 0.0; self.state.bg_y = 0.0
            self.state.bg_zoom = 100.0; self.state.bg_gloss = 0.0; self.state.bg_fit = "width"
        self.renderer.invalidate()
        self._apply_state(self.state.to_dict(), initial=True)
        self._commit_now()
        msg = f"已导入：A 面 {len(a_titles)} 首，B 面 {len(b_titles)} 首"
        if cover_path:
            msg += "，并使用专辑封面作为背景"
        msg += "。可用 Ctrl+Z 撤销导入。"
        self._set_status(msg, "success")
        return msg

    # ------------------------------------------------------------------ shortcuts / help
    def _bind_shortcuts(self):
        def guard(fn):
            def handler(event=None):
                # root.bind only fires for root and its descendants; modal
                # dialogs are separate toplevels with their own grabs.
                try:
                    top = self.root.focus_get()
                except Exception:
                    top = None
                if top is not None and top.winfo_toplevel() is not self.root:
                    return None
                fn()
                return "break"
            return handler
        b = self.root.bind
        b("<Control-n>", guard(self.new_project)); b("<Control-N>", guard(self.new_project))
        b("<Control-o>", guard(self.open_project)); b("<Control-O>", guard(self.open_project))
        b("<Control-s>", guard(lambda: self.save_project(False)))
        b("<Control-S>", guard(lambda: self.save_project(True)))  # Ctrl+Shift+S on Windows yields Control-S
        b("<Control-Shift-s>", guard(lambda: self.save_project(True)))
        b("<Control-e>", guard(self.open_export_dialog))
        b("<Control-z>", guard(self.undo)); b("<Control-Z>", guard(self.redo))
        b("<Control-y>", guard(self.redo)); b("<Control-Y>", guard(self.redo))
        b("<Control-m>", guard(self.open_musicbrainz_dialog))

    def _show_help(self):
        text = (
            "模板：EF60标签模板.psdt（600 PPI）\n"
            f"画布：{C.CW} × {C.CH} px = 92 × 42 mm（含出血）\n"
            "成品：90 × 40 mm；圆角 R1\n"
            "开孔：70 × 15.3 mm，左上 (11, 17.1) mm\n\n"
            "快捷键\n"
            "  Ctrl+N 新建      Ctrl+O 打开      Ctrl+S 保存\n"
            "  Ctrl+Shift+S 另存为               Ctrl+E 导出\n"
            "  Ctrl+Z 撤销      Ctrl+Y / Ctrl+Shift+Z 重做\n"
            "  Ctrl+M MusicBrainz 导入\n"
            "  歌单行内：Alt+↑/↓ 上移/下移，Alt+←/→ 移到另一面\n"
            "  右键歌单行：更多移动/删除选项\n"
            "  数值框：Enter 或移开焦点时提交；Esc 恢复上次有效值\n"
            "预设文件：presets/presets.json（软件文件夹内，可手动编辑）\n"
        )
        messagebox.showinfo("模板规格与快捷键", text, parent=self.root)

    def _show_about(self):
        messagebox.showinfo(
            "关于",
            f"{APP_NAME} {APP_VERSION}\n\n基于 EF60 模板的磁带标签编辑器。\n"
            "V2.1.2：背景图 X/Y 移动上限改为随图片尺寸、显示方式和缩放动态计算——最远可移到图片刚好完全离开画布；不再固定 ±20 mm。\n"
            "V2.1.1：修复右侧检查器鼠标滚轮（切标签后失效）；滚轮经过预设下拉不再误切预设。\n"
            "V2.1：原生预览与背景 mipmap 加速；右下小字/虚线预设可新建、更新并长期保存。\n"
            "V2.0：600 DPI、工程保存/打开、可撤销重做、溢出保护、色彩管理导出、新版界面。\n"
            "原 V25 文件未被修改。",
            parent=self.root,
        )


def _nonempty(values) -> bool:
    return any(str(v).strip() for v in values)


def build_app(root: tk.Tk) -> TapeLabelApp:
    return TapeLabelApp(root)
