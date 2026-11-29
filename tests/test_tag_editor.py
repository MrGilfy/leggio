# SPDX-License-Identifier: GPL-3.0-or-later
"""The tag editor's get_tags() with no GTK display or full widget setup."""

from __future__ import annotations

from leggio.ui.tags import TagEditor


class FakeEntry:
    """Only the part of Adw.EntryRow that get_tags() uses."""

    def __init__(self, text: str) -> None:
        self.text = text

    def get_text(self) -> str:
        return self.text


def test_get_tags_includes_uncommitted_comma_separated_text():
    editor = TagEditor.__new__(TagEditor)
    editor.selected_tags = ["Piano"]
    editor.entry = FakeEntry(" violin, PIANO ")
    assert editor.get_tags() == ["Piano", "violin"]
