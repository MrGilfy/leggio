# SPDX-License-Identifier: GPL-3.0-or-later
"""Tag editor row: selected tags as chips, with suggestions from the library."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from ..tags import merge_tags, parse_tags, suggest_tags


class TagChip(Gtk.Button):
    """A tag shown as a clickable chip: add it, or remove it when selected."""

    __gtype_name__ = "LeggioTagChip"

    def __init__(
        self,
        tag_name: str,
        on_remove: Callable[[str], None] | None = None,
        active: bool = True,
        on_activate: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__()
        self.tag_name = tag_name

        self.add_css_class("card")
        self.add_css_class("tag-chip")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        box.append(Gtk.Label(label=tag_name))
        self.set_child(box)

        if active:
            self.add_css_class("tag-active")
            self.set_tooltip_text(f"Remove {tag_name}")
            box.append(Gtk.Image.new_from_icon_name("window-close-symbolic"))
            if on_remove:
                self.connect("clicked", lambda _btn: on_remove(self.tag_name))
        else:
            self.set_tooltip_text("Click to add")
            if on_activate:
                self.connect("clicked", lambda _btn: on_activate(self.tag_name))


class TagEditor(Adw.PreferencesRow):
    """Entry and chips for editing a score's tags."""

    __gtype_name__ = "LeggioTagEditor"

    def __init__(
        self,
        current_tags: Sequence[str] | None = None,
        all_tags: Sequence[str] | None = None,
        num_default_suggestions: int = 3,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)

        self.selected_tags = list(current_tags or [])
        self.all_tags = list(all_tags or [])
        self.num_default_suggestions = num_default_suggestions

        self.main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(self.main_box)

        self.entry = Adw.EntryRow(title="Add tags...")
        self.entry.set_hexpand(True)
        self._changed_handler = self.entry.connect("changed", self.on_entry_changed)
        self.entry.connect("entry-activated", self.on_entry_activated)
        self.main_box.append(self.entry)

        self.suggestion_list: list[str] = []
        self.tag_suggestion_flowbox = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=10,
            column_spacing=6,
            row_spacing=6,
        )
        self.main_box.append(self.tag_suggestion_flowbox)

        self.tag_flowbox = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=10,
            column_spacing=6,
            row_spacing=6,
        )
        self.main_box.append(self.tag_flowbox)

        self.refresh_suggestions()
        self.refresh_tags()

    def get_tags(self) -> list[str]:
        """Selected tags plus any text typed but not yet added."""
        return merge_tags(self.selected_tags, parse_tags(self.entry.get_text()))

    def add_tag(self, tag: str) -> None:
        """Add comma-separated tags from the entry or a suggestion chip."""
        tags = parse_tags(tag)
        if tags:
            self.selected_tags = merge_tags(self.selected_tags, tags)
            self.refresh_tags()

        # Clearing the entry would refresh suggestions too; do it once below.
        self.entry.handler_block(self._changed_handler)
        try:
            self.entry.set_text("")
        finally:
            self.entry.handler_unblock(self._changed_handler)
        self.refresh_suggestions()

    def remove_tag(self, tag: str) -> None:
        """Remove a selected tag, ignoring case."""
        self.selected_tags = [
            name for name in self.selected_tags if name.casefold() != tag.casefold()
        ]
        self.refresh_tags()
        self.refresh_suggestions()

    def refresh_tags(self) -> None:
        """Redraw the selected tags as chips."""
        self.tag_flowbox.remove_all()
        for tag in self.selected_tags:
            chip = TagChip(tag_name=tag, on_remove=self.remove_tag)
            self.tag_flowbox.append(chip)

        self.tag_flowbox.set_visible(bool(self.selected_tags))

    def refresh_suggestions(self) -> None:
        """Offer matching tags, or the most-used ones when the entry is empty."""
        self.suggestion_list = suggest_tags(
            self.all_tags,
            self.selected_tags,
            self.entry.get_text(),
            self.num_default_suggestions,
        )
        self.tag_suggestion_flowbox.remove_all()
        for tag in self.suggestion_list:
            chip = TagChip(tag_name=tag, active=False, on_activate=self.add_tag)
            self.tag_suggestion_flowbox.append(chip)

        self.tag_suggestion_flowbox.set_visible(bool(self.suggestion_list))

    def on_entry_changed(self, _entry: Adw.EntryRow) -> None:
        self.refresh_suggestions()

    def on_entry_activated(self, _row: Adw.EntryRow) -> None:
        self.add_tag(self.entry.get_text())
