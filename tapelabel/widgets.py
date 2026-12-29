# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Small reusable Tk widgets: scroll frame, numeric entry, wheel router."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from typing import Callable

from .layout import format_number


class WheelRouter:
    """One global MouseWheel binding routes to the scrollable area under the pointer.

    Binding every ScrollFrame with bind_all would leave dead callbacks behind
    when dialogs are destroyed (the V25-style leak).  A single router owned by
    the application avoids that and is also easy to test.
    """

    def __init__(self, root: tk.Misc):
        self.root = root
        self.frames: list["ScrollFrame"] = []
        root.bind_all("<MouseWheel>", self._on_wheel, add="+")
        root.bind_all("<Button-4>", self._on_linux, add="+")
        root.bind_all("<Button-5>", self._on_linux, add="+")

    def register(self, frame: "ScrollFrame") -> None:
        if frame not in self.frames:
            self.frames.append(frame)

    def unregister(self, frame: "ScrollFrame") -> None:
        try:
            self.frames.remove(frame)
        except ValueError:
            pass

    def _alive_frames(self):
        alive = []
        for f in list(self.frames):
            try:
                if f.winfo_exists() and f.canvas.winfo_exists():
                    alive.append(f)
                else:
                    self.frames.remove(f)
            except tk.TclError:
                try:
                    self.frames.remove(f)
                except ValueError:
                    pass
        return alive

    def frame_for_widget(self, widget) -> "ScrollFrame | None":
        """Find the nearest owning ScrollFrame for an actual event widget.

        This uses Tk's widget ancestry, not pointer geometry, so it is reliable
        with DPI scaling, multiple monitors, Notebook pages that are hidden and
        remapped, and dialogs.
        """
        w = widget
        if isinstance(w, str):
            try:
                w = self.root.nametowidget(w)
            except (KeyError, tk.TclError):
                return None
        for _ in range(120):
            if w is None:
                return None
            if isinstance(w, ScrollFrame):
                try:
                    if w.canvas.winfo_exists():
                        return w
                except tk.TclError:
                    return None
                return None
            w = getattr(w, "master", None)
        return None

    def _hit(self) -> "ScrollFrame | None":
        try:
            px, py = self.root.winfo_pointerxy()
        except tk.TclError:
            return None
        # later-registered (dialog) frames win; this covers stacked contexts
        for f in reversed(self._alive_frames()):
            try:
                cv = f.canvas
                # Inactive ttk.Notebook pages stay registered but unmapped;
                # they must be skipped, not treated as dead and deleted.
                if not cv.winfo_ismapped():
                    continue
                x0, y0 = cv.winfo_rootx(), cv.winfo_rooty()
                if x0 <= px < x0 + cv.winfo_width() and y0 <= py < y0 + cv.winfo_height():
                    return f
            except tk.TclError:
                continue
        return None

    def _on_wheel(self, event):
        # Native scrollable widgets (the MB result Treeview, dialogs' Listbox,
        # scrollbars) handle their own wheel; don't double-scroll them.
        widget = getattr(event, "widget", None)
        try:
            cls = widget.winfo_class() if widget is not None else ""
        except (AttributeError, tk.TclError):
            cls = ""
        if cls in ("TScrollbar", "Listbox", "Text", "Treeview", "TSpinbox"):
            return None
        f = self.frame_for_widget(widget) if widget is not None else None
        if f is None:
            f = self._hit()
        if f is None:
            return None
        if getattr(event, "delta", 0) == 0:
            return None
        step = -1 if event.delta > 0 else 1
        amount = max(1, abs(int(event.delta)) // 120)
        f.canvas.yview_scroll(step * amount * 3, "units")
        return "break"

    def _on_linux(self, event):
        widget = getattr(event, "widget", None)
        f = self.frame_for_widget(widget) if widget is not None else None
        if f is None:
            f = self._hit()
        if f is None:
            return None
        f.canvas.yview_scroll(-3 if event.num == 4 else 3, "units")
        return "break"


class ScrollFrame(tk.Frame):
    def __init__(self, parent, bg="#FFFFFF", wheel_router: WheelRouter | None = None,
                 on_width: Callable[[int], None] | None = None, **kwargs):
        super().__init__(parent, bg=bg, **kwargs)
        self.bg = bg
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        try:
            dpi_scale = max(1.0, float(self.winfo_fpixels("1i")) / 96.0)
        except Exception:
            dpi_scale = 1.0
        self.canvas.configure(yscrollincrement=max(12, int(round(18 * dpi_scale))))
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview,
                                style="Modern.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.sb.pack(side="right", fill="y")
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self._on_width = on_width
        self._router = wheel_router
        if wheel_router is not None:
            wheel_router.register(self)
        self.inner.bind("<Configure>", self._inner_configure)
        self.canvas.bind("<Configure>", self._canvas_configure)
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _on_destroy(self, event):
        if event.widget is self and self._router is not None:
            self._router.unregister(self)

    def _inner_configure(self, _event=None):
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except tk.TclError:
            pass

    def _canvas_configure(self, event):
        try:
            self.canvas.itemconfigure(self.win, width=event.width)
        except tk.TclError:
            pass
        if callable(self._on_width):
            self._on_width(event.width)

    def scroll_to_widget(self, widget: tk.Misc, margin: int = 16):
        """Scroll so that *widget* (a descendant of inner) is visible."""
        try:
            self.update_idletasks()
            top = self.canvas.canvasy(0)
            view_h = self.canvas.winfo_height()
            wy = widget.winfo_rooty() - self.inner.winfo_rooty() + top
            wh = widget.winfo_height()
            total = max(1, self.inner.winfo_height())
            if wy < top + margin or wy + wh > top + view_h - margin:
                target = max(0.0, min(total, wy - margin))
                self.canvas.yview_moveto(target / total)
        except tk.TclError:
            pass

    def scroll_to_top(self):
        try:
            self.canvas.yview_moveto(0.0)
        except tk.TclError:
            pass


class NumberField(tk.Frame):
    """A numeric entry that only applies on Return / FocusOut.

    Typing is never rewritten while in progress.  Invalid input is reverted to
    the last valid value and an inline Chinese error is shown — no silent
    fallbacks to defaults.
    """

    def __init__(self, parent, initial: float, lo: float, hi: float, unit: str,
                 on_commit: Callable[[float], None], *, bg: str = "#FFFFFF",
                 fg: str = "#111827", muted: str = "#6B7280", danger: str = "#DC2626",
                 ui_font: str = "Microsoft YaHei UI", width: int = 7,
                 decimals: int = 2, label_name: str = ""):
        super().__init__(parent, bg=bg)
        self.lo = float(lo); self.hi = float(hi)
        self.unit = unit or ""
        self.on_commit = on_commit
        self.fmt = lambda v: format_number(v, decimals)
        self.var = tk.StringVar(value=self.fmt(initial))
        self.last_valid = float(initial)
        self._disabled = False
        self._error_visible = False
        self.entry = ttk.Entry(self, textvariable=self.var, width=width, justify="right")
        self.entry.pack(side="left")
        self.unit_label = tk.Label(self, text=self.unit, bg=bg, fg=muted,
                                   font=(ui_font, 9), padx=4)
        self.unit_label.pack(side="left")
        self.error_label = tk.Label(self, text="", bg=bg, fg=danger, anchor="w",
                                    justify="left", wraplength=max(180, width * 16),
                                    font=(ui_font, 9))
        self.entry.bind("<Return>", self._on_return, add="+")
        self.entry.bind("<KP_Enter>", self._on_return, add="+")
        self.entry.bind("<FocusOut>", self._on_focus_out, add="+")
        self.entry.bind("<Escape>", self._on_escape, add="+")
        self._label_name = label_name

    # ---- public ----
    @property
    def error_text(self) -> str:
        return str(self.error_label.cget("text"))

    def set_value(self, value: float, *, clear_error: bool = True) -> None:
        """Programmatic update (undo, slider drag, new project) — no callback."""
        try:
            f = float(value)
        except (TypeError, ValueError):
            return
        self.last_valid = f
        self.var.set(self.fmt(f))
        if clear_error:
            self.clear_error()

    def set_bounds(self, lo: float, hi: float) -> None:
        """Update the accepted range without rewriting the current text."""
        self.lo = float(lo)
        self.hi = float(hi)

    def set_enabled(self, enabled: bool) -> None:
        self._disabled = not enabled
        try:
            self.entry.state(["!disabled"] if enabled else ["disabled"])
            self.unit_label.configure(fg="#6B7280" if enabled else "#9CA3AF")
        except tk.TclError:
            pass

    def show_error(self, text: str) -> None:
        self.error_label.configure(text=text)
        if not self._error_visible:
            self.error_label.pack(side="left", padx=(8, 0))
            self._error_visible = True

    def clear_error(self) -> None:
        self.error_label.configure(text="")
        if self._error_visible:
            self.error_label.pack_forget()
            self._error_visible = False

    def commit(self) -> bool:
        """Parse the current text; apply only when valid."""
        if self._disabled:
            return False
        raw = self.var.get().strip().replace("，", ",").replace(",", ".")
        ok = False
        val = 0.0
        try:
            val = float(raw)
            ok = math.isfinite(val) and self.lo <= val <= self.hi
        except (TypeError, ValueError):
            ok = False
        if not ok:
            self.var.set(self.fmt(self.last_valid))
            self.show_error(f"请输入 {self.fmt(self.lo)}–{self.fmt(self.hi)} 之间的数字，已恢复为 {self.fmt(self.last_valid)}")
            return False
        self.clear_error()
        if abs(val - self.last_valid) > 1e-9:
            self.last_valid = val
            # Format the applied value, keeping the entry consistent.
            self.var.set(self.fmt(val))
            try:
                self.on_commit(val)
            except Exception:
                # Let the UI surface real errors; do not silently swallow them.
                raise
        else:
            self.var.set(self.fmt(val))
        return True

    # ---- events ----
    def _on_return(self, _event=None):
        self.commit()
        return "break"

    def _on_focus_out(self, _event=None):
        # Applying here is the whole point of commit-on-FocusOut.  Do not
        # bounce focus around from this callback.
        self.commit()
        return None

    def _on_escape(self, _event=None):
        self.var.set(self.fmt(self.last_valid))
        self.clear_error()
        return "break"
