# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""磁带标签生成器 2.0 入口。

运行：
    python TapeLabelMaker.py

与 V25 不同，本入口只负责启动；领域逻辑在 `tapelabel/` 包内，便于测试与维护。
"""
from __future__ import annotations

import sys
import json
import time
import tkinter as tk


def enable_dpi_awareness() -> None:
    """Declare DPI awareness before creating Tk (same intent as V25, safer)."""
    try:
        import ctypes
        try:
            # PROCESS_SYSTEM_DPI_AWARE
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            return
        except Exception:
            pass
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    except Exception:
        pass


def _smoke_test(outdir: str) -> int:
    """Headless-ish self check used after packaging: instantiate, render, write a report."""
    from pathlib import Path
    enable_dpi_awareness()
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda exc, val, tb: errors.append(f"{exc.__name__}: {val}")
    from tapelabel.ui import TapeLabelApp
    from tapelabel import __version__ as package_version
    from tapelabel.constants import APP_VERSION, CW, CH, DPI
    from tapelabel.exporter import find_cmyk_profile
    app = TapeLabelApp(root)
    end = time.time() + 0.9
    while time.time() < end:
        root.update()
        time.sleep(0.02)
    app._render_now()
    preview_img = app._rendered.get("A")
    # The on-screen preview is rendered natively at its display size; for the
    # self-check / report we explicitly exercise the 600 DPI export path.
    img, full_layout = app.renderer.render(app.state, "A")
    if img is not None:
        img.save(out / "smoke_default_A.png", "PNG", dpi=(DPI, DPI))
    report = {
        "package_version": package_version,
        "app_version": APP_VERSION,
        "frozen": bool(getattr(sys, "frozen", False)),
        "canvas": [CW, CH],
        "dpi": DPI,
        "render_size": list(img.size) if img is not None else None,
        "preview_size": list(preview_img.size) if preview_img is not None else None,
        "layout_fits": bool(full_layout.fits),
        "font": app.font_family,
        "ui_scale": app.ui_scale,
        "screen": [root.winfo_screenwidth(), root.winfo_screenheight()],
        "cmyk_profile": bool(find_cmyk_profile()),
        "errors": errors,
    }
    (out / "smoke_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        app._on_close()  # cancels scheduled callbacks cleanly
    except Exception:
        try:
            root.destroy()
        except tk.TclError:
            pass
    return 0 if img is not None and not errors else 2


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "--smoke-test":
        return _smoke_test(sys.argv[2])
    enable_dpi_awareness()
    root = tk.Tk()
    # Import after Tk is ready so ImageTk has a default root during package import.
    from tapelabel.ui import TapeLabelApp
    TapeLabelApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
