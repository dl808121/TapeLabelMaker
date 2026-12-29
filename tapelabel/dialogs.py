# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Modal dialogs: Export, MusicBrainz search, import preview."""
from __future__ import annotations

import os
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import constants as C
from . import musicbrainz as mb
from .exporter import (COLOR_MODES, FORMATS, ExportError, ExportTarget,
                       export_images, find_cmyk_profile, targets_for)
from .renderer import BackgroundError


def center_dialog(win: tk.Misc, parent: tk.Misc, width: int, height: int | None = None) -> None:
    win.update_idletasks()
    if height is None:
        height = max(win.winfo_reqheight(), 100)
    px_x, px_y = parent.winfo_rootx(), parent.winfo_rooty()
    pw, ph = parent.winfo_width(), parent.winfo_height()
    x = px_x + max(0, (pw - width) // 2)
    y = px_y + max(0, (ph - height) // 2)
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    x = max(0, min(x, sw - width))
    y = max(0, min(y, sh - height))
    win.geometry(f"{width}x{height}+{x}+{y}")


def ask_text_dialog(app, title: str, heading: str, prompt: str, initial: str = "",
                    hint: str = "") -> str | None:
    """Small styled modal text prompt (used for naming presets)."""
    P, F, px = app.palette, app.font_family, app.px
    win = tk.Toplevel(app.root)
    win.title(title); win.configure(bg=P["bg"]); win.transient(app.root); win.resizable(False, False)
    result = {"value": None}
    card = tk.Frame(win, bg=P["surface"], highlightthickness=1, highlightbackground=P["border"])
    card.pack(fill="both", expand=True, padx=px(14), pady=px(14))
    body = tk.Frame(card, bg=P["surface"]); body.pack(fill="both", expand=True, padx=px(22), pady=px(18))
    tk.Label(body, text=heading, bg=P["surface"], fg=P["text"], font=(F, 14, "bold"),
             anchor="w").pack(fill="x")
    tk.Label(body, text=prompt, bg=P["surface"], fg=P["text"], font=(F, 10),
             anchor="w", justify="left", wraplength=px(440)).pack(fill="x", pady=(px(6), px(10)))
    var = tk.StringVar(value=initial)
    entry = ttk.Entry(body, textvariable=var, width=46)
    entry.pack(fill="x")
    if hint:
        tk.Label(body, text=hint, bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w",
                 justify="left", wraplength=px(440)).pack(fill="x", pady=(px(8), 0))
    err = tk.Label(body, text="", bg=P["surface"], fg=P["danger"], font=(F, 9), anchor="w")
    err.pack(fill="x", pady=(px(4), 0))
    btns = tk.Frame(body, bg=P["surface"]); btns.pack(fill="x", pady=(px(12), 0))

    def cancel(event=None):
        result["value"] = None
        try:
            win.grab_release()
        except tk.TclError:
            pass
        win.destroy()
        return "break"

    def confirm(event=None):
        value = var.get().strip()
        if not value:
            err.configure(text="名称不能为空。")
            entry.focus_set()
            return "break"
        if len(value) > 80:
            err.configure(text="名称请控制在 80 个字符以内。")
            return "break"
        result["value"] = value
        try:
            win.grab_release()
        except tk.TclError:
            pass
        win.destroy()
        return "break"

    ttk.Button(btns, text="取消", command=cancel).pack(side="right")
    ttk.Button(btns, text="保存预设", style="Accent.TButton", command=confirm).pack(
        side="right", padx=(0, px(10)))
    win.protocol("WM_DELETE_WINDOW", cancel)
    win.bind("<Return>", confirm); win.bind("<Escape>", cancel)
    center_dialog(win, app.root, px(540))
    win.grab_set()
    win.after(30, lambda: (entry.focus_set(), entry.select_range(0, "end")))
    win.wait_window(win)
    return result["value"]


# ============================================================================
# Export dialog
# ============================================================================

class ExportDialog:
    def __init__(self, app, initial_side: str = "A+B"):
        self.app = app
        self.px = app.px
        P, F = app.palette, app.font_family
        self.side_var = tk.StringVar(value=initial_side)
        self.fmt_var = tk.StringVar(value="png")
        self.color_var = tk.StringVar(value="rgb")
        self.cmyk_path = find_cmyk_profile()

        self.dlg = tk.Toplevel(app.root)
        self.dlg.title("导出标签")
        self.dlg.configure(bg=P["bg"])
        self.dlg.transient(app.root)
        self.dlg.resizable(False, False)
        self.dlg.protocol("WM_DELETE_WINDOW", self._cancel)
        self.dlg.bind("<Escape>", lambda e: self._cancel())
        self.dlg.bind("<Return>", lambda e: self._export())

        card = tk.Frame(self.dlg, bg=P["surface"], highlightthickness=1,
                        highlightbackground=P["border"])
        card.pack(fill="both", expand=True, padx=self.px(16), pady=self.px(16))
        body = tk.Frame(card, bg=P["surface"])
        body.pack(fill="both", expand=True, padx=self.px(24), pady=self.px(22))

        tk.Label(body, text="导出标签", bg=P["surface"], fg=P["text"],
                 font=(F, 16, "bold"), anchor="w").pack(fill="x")
        tk.Label(body, text="选择输出的面、文件格式与色彩模式。RGB 适合通用查看；含 ICC 的 CMYK 适合送印。",
                 bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w",
                 justify="left", wraplength=self.px(540)).pack(fill="x", pady=(self.px(4), self.px(14)))

        self._section(body, "导出的面")
        row = tk.Frame(body, bg=P["surface"]); row.pack(fill="x", pady=(0, self.px(12)))
        for val, txt in (("A", "A 面"), ("B", "B 面"), ("A+B", "A+B（两个文件）")):
            ttk.Radiobutton(row, text=txt, value=val, variable=self.side_var,
                            command=self._refresh, style="Surface.TRadiobutton").pack(
                side="left", padx=(0, self.px(18)))

        self._section(body, "文件格式")
        row = tk.Frame(body, bg=P["surface"]); row.pack(fill="x", pady=(0, self.px(12)))
        for fmt in ("png", "jpg", "tiff"):
            ttk.Radiobutton(row, text=FORMATS[fmt]["label"], value=fmt, variable=self.fmt_var,
                            command=self._on_fmt_change, style="Surface.TRadiobutton").pack(
                side="left", padx=(0, self.px(18)))

        self._section(body, "色彩模式")
        row = tk.Frame(body, bg=P["surface"]); row.pack(fill="x", pady=(0, self.px(4)))
        ttk.Radiobutton(row, text=COLOR_MODES["rgb"], value="rgb", variable=self.color_var,
                        command=self._refresh, style="Surface.TRadiobutton").pack(
            side="left", padx=(0, self.px(18)))
        self.rb_cmyk = ttk.Radiobutton(row, text=COLOR_MODES["cmyk"], value="cmyk",
                                       variable=self.color_var, command=self._refresh,
                                       style="Surface.TRadiobutton")
        self.rb_cmyk.pack(side="left")
        note = ("CMYK 使用系统 ICC：" + Path(self.cmyk_path).name + "（嵌入文件）"
                if self.cmyk_path else "未检测到系统 CMYK ICC 配置，CMYK 导出不可用；请使用 RGB 或安装 ICC。")
        tk.Label(body, text=note, bg=P["surface"], fg=P["muted"], font=(F, 9),
                 anchor="w", justify="left", wraplength=self.px(540)).pack(fill="x", pady=(0, self.px(12)))
        tk.Label(body, text="PNG 不支持 CMYK：选择 PNG 时仅可导出 RGB。",
                 bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w").pack(fill="x", pady=(0, self.px(12)))

        self.summary = tk.Label(body, text="", bg=P["surface"], fg=P["text"],
                                font=(F, 10), anchor="w", justify="left",
                                wraplength=self.px(540))
        self.summary.pack(fill="x", pady=(self.px(4), self.px(16)))

        btns = tk.Frame(body, bg=P["surface"]); btns.pack(fill="x")
        ttk.Button(btns, text="取消", command=self._cancel).pack(side="right")
        self.export_btn = ttk.Button(btns, text="导出…", style="Accent.TButton",
                                     command=self._export)
        self.export_btn.pack(side="right", padx=(0, self.px(10)))

        self._refresh()
        center_dialog(self.dlg, app.root, self.px(600))
        self.dlg.grab_set()
        self._focus_job = self.dlg.after(50, lambda: self._safe_focus(self.export_btn))

    def _safe_focus(self, widget):
        try:
            widget.focus_set()
        except tk.TclError:
            pass

    def _section(self, parent, text):
        tk.Label(parent, text=text, bg=self.app.palette["surface"],
                 fg=self.app.palette["muted"], font=(self.app.font_family, 9, "bold"),
                 anchor="w").pack(fill="x", pady=(self.px(2), self.px(4)))

    def _on_fmt_change(self):
        if self.fmt_var.get() == "png" and self.color_var.get() == "cmyk":
            self.color_var.set("rgb")
        self._refresh()

    def _refresh(self):
        P, F = self.app.palette, self.app.font_family
        fmt = self.fmt_var.get()
        cmyk_ok = bool(self.cmyk_path) and fmt in ("jpg", "tiff")
        try:
            self.rb_cmyk.configure(state="normal" if cmyk_ok else "disabled")
        except tk.TclError:
            return
        if not cmyk_ok and self.color_var.get() == "cmyk":
            self.color_var.set("rgb")
        side = self.side_var.get()
        sides_txt = {"A": "A 面 → 单张图片", "B": "B 面 → 单张图片", "A+B": "A+B → 两个文件（-A / -B）"}[side]
        mode = "RGB · sRGB" if self.color_var.get() == "rgb" else "CMYK · 嵌入 ICC"
        self.summary.configure(
            text=f"将导出：{sides_txt}\n格式：{FORMATS[fmt]['label']}　·　色彩：{mode}\n"
                 f"输出：{C.CW} × {C.CH} px　·　{C.DPI} DPI　·　92 × 42 mm（含出血）"
        )

    def _cancel(self):
        job = getattr(self, "_focus_job", None)
        if job is not None:
            try:
                self.dlg.after_cancel(job)
            except tk.TclError:
                pass
            self._focus_job = None
        try:
            self.dlg.grab_release()
        except tk.TclError:
            pass
        self.dlg.destroy()

    def _export(self):
        app = self.app
        side = self.side_var.get()
        sides = ["A", "B"] if side == "A+B" else [side]
        fmt = self.fmt_var.get()
        mode = self.color_var.get()
        blockers = app.export_blockers(sides)
        if blockers:
            messagebox.showwarning("暂时不能导出", "请先处理以下问题：\n\n" + "\n".join("• " + b for b in blockers),
                                   parent=self.dlg)
            return
        info = FORMATS[fmt]
        ext = info["ext"]
        stem = app.project_base_name()
        if len(sides) == 1:
            initialfile = f"{stem}-{sides[0]}{ext}"
        else:
            initialfile = f"{stem}{ext}"
        initialdir = app.last_export_dir or (str(Path(app.saved_path).parent) if app.saved_path else str(Path.home()))
        path = filedialog.asksaveasfilename(
            parent=self.dlg, title="选择导出文件",
            initialdir=initialdir, initialfile=initialfile,
            defaultextension=ext,
            filetypes=[(FORMATS[fmt]["label"], f"*{ext}"), ("所有文件", "*.*")],
        )
        if not path:
            return
        targets = targets_for(path, fmt, sides)
        existing = [t.path for t in targets if os.path.exists(t.path)]
        if existing:
            names = "\n".join("• " + Path(p).name for p in existing)
            if not messagebox.askyesno("确认覆盖", "以下文件已存在，将被覆盖：\n\n" + names, parent=self.dlg):
                return
        try:
            images = app.prepare_export_images(sides)
            written = export_images(images, targets, fmt, mode)
        except (ExportError, BackgroundError) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.dlg)
            return
        except Exception as exc:
            messagebox.showerror("导出失败", f"导出时发生未预期的错误：{exc}", parent=self.dlg)
            return
        if written:
            app.last_export_dir = str(Path(written[0]).parent)
        self._cancel()
        app.after_export_success(written)


# ============================================================================
# MusicBrainz search dialog
# ============================================================================

class MusicBrainzDialog:
    def __init__(self, app):
        self.app = app
        self.px = app.px
        P, F = app.palette, app.font_family
        self.dlg = tk.Toplevel(app.root)
        self.dlg.title("从 MusicBrainz 导入")
        self.dlg.configure(bg=P["bg"])
        self.dlg.transient(app.root)
        self.dlg.protocol("WM_DELETE_WINDOW", self._on_close)
        self.dlg.bind("<Escape>", lambda e: self._on_close())
        self.album_var = tk.StringVar()
        self.artist_var = tk.StringVar()
        self._queue: queue.Queue = queue.Queue()
        self._token = 0
        self._pending: str | None = None
        self._closing = False
        self._poll_job = None
        self._preview_poll_job = None
        self._focus_job = None
        self._results: list[dict] = []
        self._offset = 0
        self._limit = 25
        self._last_full = False
        self._dialog_ref = None

        outer = tk.Frame(self.dlg, bg=P["bg"])
        outer.pack(fill="both", expand=True, padx=self.px(14), pady=self.px(14))
        outer.grid_rowconfigure(2, weight=1)
        outer.grid_columnconfigure(0, weight=1)

        # ---- search card ----
        top = tk.Frame(outer, bg=P["surface"], highlightthickness=1,
                       highlightbackground=P["border"])
        top.grid(row=0, column=0, sticky="ew")
        form = tk.Frame(top, bg=P["surface"]); form.pack(fill="x", padx=self.px(18), pady=self.px(14))
        form.grid_columnconfigure(1, weight=1)
        tk.Label(form, text="专辑", bg=P["surface"], fg=P["text"], font=(F, 10)).grid(
            row=0, column=0, sticky="w", padx=(0, self.px(10)), pady=self.px(4))
        self.album_entry = ttk.Entry(form, textvariable=self.album_var)
        self.album_entry.grid(row=0, column=1, sticky="ew", pady=self.px(4))
        tk.Label(form, text="艺术家", bg=P["surface"], fg=P["text"], font=(F, 10)).grid(
            row=1, column=0, sticky="w", padx=(0, self.px(10)), pady=self.px(4))
        self.artist_entry = ttk.Entry(form, textvariable=self.artist_var)
        self.artist_entry.grid(row=1, column=1, sticky="ew", pady=self.px(4))
        self.search_btn = ttk.Button(form, text="搜索", style="Accent.TButton", command=self._on_search)
        self.search_btn.grid(row=0, column=2, rowspan=2, sticky="ns", padx=(self.px(12), 0), pady=self.px(4))

        self.status_label = tk.Label(outer, text="填写专辑名和/或艺术家后点击“搜索”。",
                                     bg=P["bg"], fg=P["muted"], font=(F, 9), anchor="w",
                                     justify="left", wraplength=self.px(760))
        self.status_label.grid(row=1, column=0, sticky="ew", pady=(self.px(8), self.px(6)))

        # ---- results card ----
        mid = tk.Frame(outer, bg=P["surface"], highlightthickness=1,
                       highlightbackground=P["border"])
        mid.grid(row=2, column=0, sticky="nsew")
        mid.grid_rowconfigure(0, weight=1); mid.grid_columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(mid, columns=("title", "artist", "year", "tracks", "country"),
                                 show="headings", style="MB.Treeview", height=12, selectmode="browse")
        cols = (("title", "标题", 300, "w"), ("artist", "艺术家", 170, "w"),
                ("year", "年份", 60, "center"), ("tracks", "曲目", 55, "center"),
                ("country", "国家", 60, "center"))
        for cid, label, w, anchor in cols:
            self.tree.heading(cid, text=label, anchor=anchor)
            self.tree.column(cid, width=self.px(w), minwidth=self.px(max(45, w // 2)),
                             anchor=anchor, stretch=(cid in ("title", "artist")))
        sb = ttk.Scrollbar(mid, orient="vertical", command=self.tree.yview,
                           style="Modern.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(self.px(6), 0), pady=self.px(6))
        sb.grid(row=0, column=1, sticky="ns", pady=self.px(6), padx=(0, self.px(4)))
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-Button-1>", self._on_double_click)
        mid.grid_rowconfigure(0, weight=1); mid.grid_columnconfigure(0, weight=1)

        # ---- footer ----
        foot = tk.Frame(outer, bg=P["bg"]); foot.grid(row=3, column=0, sticky="ew", pady=(self.px(10), 0))
        foot.grid_columnconfigure(0, weight=1)
        left = tk.Frame(foot, bg=P["bg"]); left.grid(row=0, column=0, sticky="w")
        self.more_btn = ttk.Button(left, text="加载更多", command=self._on_more, state="disabled")
        self.more_btn.pack(side="left")
        self.close_btn = ttk.Button(foot, text="关闭", command=self._on_close)
        self.close_btn.grid(row=0, column=2, sticky="e")
        self.import_btn = ttk.Button(foot, text="导入所选…", style="Accent.TButton",
                                     command=self._on_import, state="disabled")
        self.import_btn.grid(row=0, column=1, sticky="e", padx=(0, self.px(10)))

        self.album_entry.bind("<Return>", lambda e: self._on_search())
        self.artist_entry.bind("<Return>", lambda e: self._on_search())

        sw, sh = app.root.winfo_screenwidth(), app.root.winfo_screenheight()
        w = min(self.px(840), sw - 40)
        h = min(self.px(680), sh - 80)
        center_dialog(self.dlg, app.root, w, h)
        self.dlg.minsize(min(self.px(620), w), min(self.px(460), h))
        self.dlg.grab_set()
        self._focus_job = self.dlg.after(30, lambda: self._safe_focus(self.album_entry))
        self._poll_job = self.dlg.after(60, self._poll_queue)

    def _safe_focus(self, widget):
        try:
            widget.focus_set()
        except tk.TclError:
            pass

    def _on_close(self):
        if self._closing:
            return
        self._closing = True
        self._token += 1
        self._pending = None
        for job in (self._poll_job, self._preview_poll_job, self._focus_job):
            if job is not None:
                try:
                    self.dlg.after_cancel(job)
                except tk.TclError:
                    pass
        self._poll_job = self._preview_poll_job = self._focus_job = None
        try:
            self.dlg.grab_release()
        except tk.TclError:
            pass
        try:
            self.dlg.destroy()
        except tk.TclError:
            pass
        # Drop the dialog reference from the app; any in-flight worker result
        # is simply left in the private queue and ignored.
        try:
            if getattr(self.app, "_mb_dialog", None) is self:
                self.app._mb_dialog = None
        except Exception:
            pass

    def _set_status(self, text: str, kind: str = "muted"):
        colors = {"muted": self.app.palette["muted"], "ok": self.app.palette["success"],
                  "warn": self.app.palette["warning"], "error": self.app.palette["danger"],
                  "info": self.app.palette["primary"]}
        try:
            self.status_label.configure(text=text, fg=colors.get(kind, colors["muted"]))
        except tk.TclError:
            pass

    def _refresh_buttons(self):
        try:
            sel = bool(self.tree.selection())
            self.import_btn.configure(state="normal" if (sel and self._pending is None) else "disabled")
            self.more_btn.configure(state="normal" if (self._last_full and self._pending is None) else "disabled")
        except tk.TclError:
            pass

    def _on_select(self, _event=None):
        self._refresh_buttons()

    def _on_double_click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid:
            self.tree.selection_set(iid)
            self._on_import()

    # ---- async plumbing: worker only touches queue, main thread polls ----
    def _bg_search(self, token, album, artist, offset):
        try:
            res = mb.search_releases(album, artist, limit=self._limit, offset=offset)
            self._queue.put(("search", token, offset, res, None))
        except Exception as exc:  # converted to a friendly line on the main thread
            self._queue.put(("search", token, offset, None, exc))

    def _bg_details(self, token, mbid, want_cover):
        try:
            release = mb.get_release(mbid)
        except Exception as exc:
            self._queue.put(("details", token, None, None, None, exc))
            return
        cover_path = None
        cover_err = None
        if want_cover:
            try:
                cover_path = mb.download_cover(mbid, C.cover_cache_dir())
            except Exception as exc:
                cover_err = str(exc)
        self._queue.put(("details", token, release, cover_path, cover_err, None))

    def _on_search(self):
        album, artist = self.album_var.get().strip(), self.artist_var.get().strip()
        if not album and not artist:
            self._set_status("请至少填写专辑名或艺术家。", "error")
            return
        self._token += 1
        token = self._token
        self._pending = "search"
        self._results.clear(); self._offset = 0
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        self._last_full = False
        self._refresh_buttons()
        self._set_status("搜索中…（可继续修改条件并再次搜索，旧结果会被丢弃）", "info")
        threading.Thread(target=self._bg_search, args=(token, album, artist, 0), daemon=True).start()

    def _on_more(self):
        if self._pending is not None or not self._last_full:
            return
        album, artist = self.album_var.get().strip(), self.artist_var.get().strip()
        if not album and not artist:
            return
        self._token += 1
        token = self._token
        self._pending = "more"
        self._refresh_buttons()
        self._set_status("正在加载更多结果…", "info")
        threading.Thread(target=self._bg_search, args=(token, album, artist, self._offset), daemon=True).start()

    def _on_import(self):
        sel = self.tree.selection()
        if not sel:
            return
        if self._pending is not None:
            return
        try:
            idx = int(sel[0])
            item = self._results[idx]
        except (ValueError, IndexError):
            return
        self._token += 1
        token = self._token
        self._pending = "details"
        self._refresh_buttons()
        self._set_status(f"正在获取《{item['title']}》的曲目和封面…", "info")
        threading.Thread(target=self._bg_details,
                         args=(token, item["id"], True), daemon=True).start()

    def _poll_queue(self):
        self._poll_job = None
        if self._closing:
            return
        try:
            if not self.dlg.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            while True:
                msg = self._queue.get_nowait()
                kind, token = msg[0], msg[1]
                if token != self._token:
                    continue  # stale response from a superseded request
                if kind == "search":
                    _, _, offset, res, err = msg
                    self._pending = None
                    if err is not None:
                        self._set_status(f"搜索失败：{err}", "error")
                        self._refresh_buttons()
                        continue
                    res = res or []
                    if offset == 0:
                        self._results = list(res)
                    else:
                        self._results.extend(res)
                    self._offset = len(self._results)
                    self._last_full = len(res) >= self._limit
                    for r in res:
                        self._insert_result(r)
                    if not self._results:
                        self._set_status("没有找到匹配的专辑。请尝试简化关键词，或只填专辑名。", "warn")
                    else:
                        self._set_status(f"共显示 {len(self._results)} 个结果。双击条目或选择后点“导入所选…”。", "ok")
                    self._refresh_buttons()
                elif kind == "details":
                    _, _, release, cover_path, cover_err, err = msg
                    self._pending = None
                    if err is not None:
                        self._set_status(f"获取专辑详情失败：{err}", "error")
                        self._refresh_buttons()
                        continue
                    if not release or not release.get("tracks"):
                        self._set_status("这张专辑没有可导入的曲目。", "warn")
                        self._refresh_buttons()
                        continue
                    self._open_import_preview(release, cover_path, cover_err)
        except queue.Empty:
            pass
        except tk.TclError:
            return
        try:
            self._poll_job = self.dlg.after(60, self._poll_queue)
        except tk.TclError:
            pass

    def _insert_result(self, r: dict):
        # find this dict's index by identity (two releases may have equal fields)
        try:
            idx = next(i for i, x in enumerate(self._results) if x is r)
        except StopIteration:
            idx = len(self._results) - 1
        title = r.get("title", "(无标题)")
        if r.get("disambiguation"):
            title = f"{title}（{r['disambiguation']}）"
        year = r.get("year", "") or "—"
        tracks = r.get("track_count")
        self.tree.insert("", "end", iid=str(idx),
                         values=(title, r.get("artist", ""), year, (str(tracks) if tracks else "—"),
                                 r.get("country", "") or "—"))

    def _open_import_preview(self, release, cover_path, cover_err):
        self._refresh_buttons()
        preview = ImportPreviewDialog(self.app, self.dlg, release, cover_path, cover_err)
        self._dialog_ref = preview
        self._set_status("请在确认窗口选择 A 面曲目数、是否使用封面，然后点“导入到歌单”。", "info")
        # Do not call wait_window here: we are inside a Tk `after` callback,
        # and blocking it would freeze polling and make the flow untestable.
        self._preview_poll_job = self.dlg.after(80, self._poll_preview_closed)

    def _poll_preview_closed(self):
        self._preview_poll_job = None
        preview = self._dialog_ref
        if preview is None or self._closing:
            return
        try:
            exists = bool(preview.top.winfo_exists())
        except tk.TclError:
            exists = False
        if exists:
            try:
                self._preview_poll_job = self.dlg.after(80, self._poll_preview_closed)
            except tk.TclError:
                pass
            return
        self._dialog_ref = None
        try:
            self.dlg.grab_set()
        except tk.TclError:
            return
        if preview.result is None:
            self._set_status("已取消导入，歌单未改动。", "muted")
            return
        result = preview.result
        cover_path = preview.cover_path if (result.get("use_cover") and preview.cover_path
                                            and Path(preview.cover_path).is_file()) else None
        message = self.app.apply_musicbrainz_import(result["a_titles"], result["b_titles"],
                                                     cover_path)
        self._set_status(message, "ok")


# ============================================================================
# Import preview (split point + cover + overwrite notice)
# ============================================================================

class ImportPreviewDialog:
    def __init__(self, app, parent, release: dict, cover_path: str | None, cover_error: str | None):
        self.app = app; self.parent = parent
        self.px = app.px; P = app.palette; F = app.font_family
        self.release = release
        self.tracks = list(release.get("tracks") or [])
        self.cover_path = cover_path
        self.result = None
        self.top = tk.Toplevel(parent)
        self.top.title("确认导入")
        self.top.configure(bg=P["bg"])
        self.top.transient(parent)
        self.top.protocol("WM_DELETE_WINDOW", self._cancel)
        self.top.bind("<Escape>", lambda e: self._cancel())

        outer = tk.Frame(self.top, bg=P["bg"]); outer.pack(fill="both", expand=True, padx=self.px(14), pady=self.px(14))
        card = tk.Frame(outer, bg=P["surface"], highlightthickness=1, highlightbackground=P["border"])
        card.pack(fill="both", expand=True)
        body = tk.Frame(card, bg=P["surface"]); body.pack(fill="both", expand=True, padx=self.px(20), pady=self.px(16))
        title = release.get("title") or "（未命名专辑）"
        artist = release.get("artist") or ""
        tk.Label(body, text=f"《{title}》", bg=P["surface"], fg=P["text"], font=(F, 15, "bold"),
                 anchor="w").pack(fill="x")
        tk.Label(body, text=artist, bg=P["surface"], fg=P["muted"], font=(F, 10), anchor="w").pack(fill="x", pady=(0, self.px(6)))
        tk.Label(body, text="导入将替换当前 A/B 面歌单；可用 Ctrl+Z 撤销。请先确认 A 面的曲目数量：",
                 bg=P["surface"], fg=P["text"], font=(F, 9), anchor="w", justify="left",
                 wraplength=self.px(700)).pack(fill="x", pady=(0, self.px(8)))

        listwrap = tk.Frame(body, bg=P["surface"], highlightthickness=1, highlightbackground=P["border"])
        listwrap.pack(fill="both", expand=True)
        listwrap.grid_rowconfigure(0, weight=1); listwrap.grid_columnconfigure(0, weight=1)
        self.listbox = tk.Listbox(listwrap, bg=P["surface"], fg=P["text"], bd=0, highlightthickness=0,
                                  font=(F, 10), activestyle="none", selectmode="browse", height=14)
        sb = ttk.Scrollbar(listwrap, orient="vertical", command=self.listbox.yview,
                           style="Modern.Vertical.TScrollbar")
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.grid(row=0, column=0, sticky="nsew", padx=(self.px(8), 0), pady=self.px(6))
        sb.grid(row=0, column=1, sticky="ns", padx=(0, self.px(4)), pady=self.px(6))
        self._fill_list()

        ctrl = tk.Frame(body, bg=P["surface"]); ctrl.pack(fill="x", pady=(self.px(10), self.px(4)))
        tk.Label(ctrl, text="A 面曲目数", bg=P["surface"], fg=P["text"], font=(F, 10)).pack(side="left")
        self.count_var = tk.StringVar(value=str((len(self.tracks) + 1) // 2))
        self.count_box = ttk.Spinbox(ctrl, from_=0, to=len(self.tracks), textvariable=self.count_var,
                                     width=5, justify="right", command=self._update_summary)
        self.count_box.pack(side="left", padx=(self.px(8), self.px(6)))
        self.count_var.trace_add("write", lambda *_: self._update_summary())
        tk.Label(ctrl, text=f"/ {len(self.tracks)} 首", bg=P["surface"], fg=P["muted"], font=(F, 9)).pack(side="left")

        self.summary_a = tk.Label(body, text="", bg=P["surface"], fg=P["primary"], font=(F, 10, "bold"), anchor="w")
        self.summary_a.pack(fill="x", pady=(self.px(8), 0))
        self.summary_b = tk.Label(body, text="", bg=P["surface"], fg=P["primary"], font=(F, 10, "bold"), anchor="w")
        self.summary_b.pack(fill="x", pady=(self.px(2), self.px(8)))
        self.count_error = tk.Label(body, text="", bg=P["surface"], fg=P["danger"], font=(F, 9), anchor="w")

        if cover_path:
            self.cover_var = tk.BooleanVar(value=True)
            ttk.Checkbutton(body, text="使用专辑封面作为新背景（将替换当前背景）", variable=self.cover_var,
                            style="Surface.TCheckbutton").pack(anchor="w", pady=(0, self.px(2)))
        else:
            self.cover_var = tk.BooleanVar(value=False)
            msg = ("未能获取专辑封面：" + cover_error) if cover_error else "这张专辑没有可用的封面图。"
            tk.Label(body, text=msg, bg=P["surface"], fg=P["muted"], font=(F, 9), anchor="w").pack(anchor="w")

        btns = tk.Frame(body, bg=P["surface"]); btns.pack(fill="x", pady=(self.px(12), 0))
        ttk.Button(btns, text="取消", command=self._cancel).pack(side="right")
        ttk.Button(btns, text="导入到歌单", style="Accent.TButton", command=self._confirm).pack(side="right", padx=(0, self.px(10)))
        self.btn_import = btns.winfo_children()[-1]

        self._update_summary()
        sw, sh = self.top.winfo_screenwidth(), self.top.winfo_screenheight()
        w = min(self.px(760), sw - 40); h = min(self.px(700), sh - 80)
        center_dialog(self.top, parent, w, h)
        self.top.minsize(min(self.px(560), w), min(self.px(480), h))
        self.top.grab_set()
        self.top.after(40, lambda: self.count_box.focus_set())

    def _fill_list(self):
        last_disc = None
        idx = 0
        for t in self.tracks:
            d = t.get("disc", 1)
            if d != last_disc:
                label = f"── 碟 {d}" + (f"：{t.get('disc_title')}" if t.get("disc_title") else "") + " ──"
                self.listbox.insert("end", label)
                self.listbox.itemconfig("end", fg=self.app.palette["muted"])
                last_disc = d
            idx += 1
            dur = mb.format_duration(t.get("length", 0))
            self.listbox.insert("end", f"{idx:02d}   {t.get('title', '')}    [{dur}]")

    def _count(self) -> int | None:
        raw = self.count_var.get().strip()
        try:
            k = int(raw)
        except (TypeError, ValueError):
            return None
        if k < 0 or k > len(self.tracks):
            return None
        return k

    def _update_summary(self):
        k = self._count()
        try:
            if k is None:
                self.summary_a.configure(text="请输入有效的曲目数量")
                self.summary_b.configure(text="")
                self.count_error.configure(text=f"请输入 0–{len(self.tracks)} 之间的整数。")
                self.count_error.pack(fill="x", pady=(0, self.px(4)))
                return
            self.count_error.pack_forget()
            a, b = mb.split_tracks(self.tracks, k)
            da = sum(t.get("length", 0) for t in a); db = sum(t.get("length", 0) for t in b)
            self.summary_a.configure(text=f"A 面：{len(a)} 首 · 时长约 {mb.format_duration(da)}")
            self.summary_b.configure(text=f"B 面：{len(b)} 首 · 时长约 {mb.format_duration(db)}")
        except tk.TclError:
            pass

    def _confirm(self):
        k = self._count()
        if k is None:
            self._update_summary()
            return
        a, b = mb.split_tracks(self.tracks, k)
        use_cover = bool(self.cover_var.get()) and bool(self.cover_path)
        self.result = {
            "a_titles": [t["title"] for t in a],
            "b_titles": [t["title"] for t in b],
            "a_count": k,
            "use_cover": use_cover,
            "cover_path": self.cover_path if use_cover else None,
        }
        self._close()

    def _cancel(self):
        self.result = None
        self._close()

    def _close(self):
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass
