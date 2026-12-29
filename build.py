# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Build release/TapeLabelMaker.exe with PyInstaller.

Requirements:
    pip install -r requirements-build.txt
Usage:
    python build.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    args = [
        # Deliberately onedir: a single-file build extracts its runtime to
        # %TEMP% at start; onedir starts faster, is easier to inspect and was
        # the artifact verified by the packaged smoke test.
        "--noconfirm", "--clean", "--windowed",
        "--name", "TapeLabelMaker",
        "--icon", str(ROOT / "assets" / "icon.ico"),
        "--version-file", str(ROOT / "assets" / "version_info.txt"),
        "--add-data", f"{ROOT / 'assets'};assets",
        "--paths", str(ROOT),
        # Use a fresh output directory; the legacy `dist/` belongs to an older version.
        "--distpath", str(ROOT / "release"),
        "--workpath", str(ROOT / "build" / "v26"),
        "--specpath", str(ROOT / "build"),
        str(ROOT / "TapeLabelMaker.py"),
    ]
    print("running:", sys.executable, "-m PyInstaller", " ".join(args))
    rc = subprocess.call([sys.executable, "-m", "PyInstaller", *args], cwd=str(ROOT))
    if rc == 0:
        # Presets are editable user data next to the exe, NOT inside _internal.
        # Ship the defaults with every fresh build so the first run has EF60 etc.
        src = ROOT / "presets"
        dst = ROOT / "release" / "TapeLabelMaker" / "presets"
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
            print("copied presets ->", dst)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
