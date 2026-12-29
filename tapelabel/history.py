# -*- coding: utf-8 -*-
# Copyright (c) 2026 DGAS
# SPDX-License-Identifier: GPL-3.0-only
"""Linear undo/redo timeline.

The UI commits a snapshot after a short idle period (or explicitly before a
new action / undo).  Unlike V25's heuristic "push everything older than 0.8 s"
this never loses the initial state and never loses the redo branch by accident.
"""
from __future__ import annotations

from copy import deepcopy


class Timeline:
    def __init__(self, initial: dict, limit: int = 100):
        self.limit = max(2, int(limit))
        self._entries: list[dict] = [deepcopy(initial)]
        self.index = 0

    @property
    def entries(self) -> list[dict]:
        return self._entries

    @property
    def can_undo(self) -> bool:
        return self.index > 0

    @property
    def can_redo(self) -> bool:
        return self.index < len(self._entries) - 1

    def reset(self, snapshot: dict) -> None:
        self._entries = [deepcopy(snapshot)]
        self.index = 0

    def commit(self, snapshot: dict) -> bool:
        """Append *snapshot* if it differs from the current entry.

        Returns True when a new history entry was created.  Committing after an
        undo discards the redo branch, as every editor does.
        """
        if snapshot == self._entries[self.index]:
            return False
        del self._entries[self.index + 1:]
        self._entries.append(deepcopy(snapshot))
        if len(self._entries) > self.limit:
            drop = len(self._entries) - self.limit
            del self._entries[:drop]
            self.index = max(0, self.index - drop)
        self.index = len(self._entries) - 1
        return True

    def undo(self) -> dict | None:
        if not self.can_undo:
            return None
        self.index -= 1
        return deepcopy(self._entries[self.index])

    def redo(self) -> dict | None:
        if not self.can_redo:
            return None
        self.index += 1
        return deepcopy(self._entries[self.index])
