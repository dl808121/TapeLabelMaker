# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Temp dirs for tests (plain uuid dirs avoid ACL problems).

Use a plain uuid directory under the system temp folder;
the helper only affects tests, not the application.

"""
from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

_BASE = Path(tempfile.gettempdir()) / "tapelabel_tests"


def make_tmpdir(prefix: str = "case_") -> Path:
    _BASE.mkdir(parents=True, exist_ok=True)
    p = _BASE / (prefix + uuid.uuid4().hex[:10])
    p.mkdir(parents=True, exist_ok=True)
    return p


def drop_tmpdir(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
