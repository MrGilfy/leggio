# SPDX-License-Identifier: GPL-3.0-or-later
"""Tag editor rows: selected tags as chips, with suggestions from the library."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango  # noqa: E402

from ..tags import BulkTag, BulkTags, merge_tags, parse_tags, suggest_tags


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
        # As wide as its name, not as its column in the flowbox.
        self.set_halign(Gtk.Align.START)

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


class TagEditor:
    """Entry and chips for editing a score's tags.

    Two rows of one preferences group: an AdwEntryRow only works directly
    inside a GtkListBox, so the chips get a row of their own below it.
    """

    def __init__(
        self,
        current_tags: Sequence[str] | None = None,
        all_tags: Sequence[str] | None = None,
        num_default_suggestions: int = 3,
    ) -> None:
        self.selected_tags = list(current_tags or [])
        self.all_tags = list(all_tags or [])
        self.num_default_suggestions = num_default_suggestions

        self.entry = Adw.EntryRow(title="Add tags...")
        self._changed_handler = self.entry.connect("changed", self.on_entry_changed)
        self.entry.connect("entry-activated", self.on_entry_activated)

        self.suggestion_list: list[str] = []
        self.tag_suggestion_flowbox = self._chip_box()
        self.tag_flowbox = self._chip_box()

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("tag-chips")
        box.append(self.tag_suggestion_flowbox)
        box.append(self.tag_flowbox)
        # Not focusable or activatable itself: Tab goes straight to the chips.
        self.chips_row = Adw.PreferencesRow(
            activatable=False, focusable=False, child=box
        )

        self.refresh_suggestions()
        self.refresh_tags()

    @staticmethod
    def _chip_box() -> Gtk.FlowBox:
        return Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE,
            max_children_per_line=10,
            column_spacing=6,
            row_spacing=6,
        )

    def add_to(self, group: Adw.PreferencesGroup) -> None:
        """Append the editor's rows to a preferences group."""
        group.add(self.entry)
        group.add(self.chips_row)

    def get_tags(self) -> list[str]:
        """Selected tags plus any text typed but not yet added."""
        return merge_tags(self.selected_tags, parse_tags(self.entry.get_text()))

    def add_tag(self, tag: str) -> None:
        """Add comma-separated tags from the entry or a suggestion chip."""
        tags = parse_tags(tag)
        if tags:
            self._select(tags)
            self.refresh_tags()

        # Clearing the entry would refresh suggestions too; do it once below.
        self.entry.handler_block(self._changed_handler)
        try:
            self.entry.set_text("")
        finally:
            self.entry.handler_unblock(self._changed_handler)
        self.refresh_suggestions()

    def _select(self, tags: list[str]) -> None:
        self.selected_tags = merge_tags(self.selected_tags, tags)

    def remove_tag(self, tag: str) -> None:
        """Remove a selected tag, ignoring case."""
        self.selected_tags = [
            name for name in self.selected_tags if name.casefold() != tag.casefold()
        ]
        self.refresh_tags()
        self.refresh_suggestions()

    def refresh_tags(self) -> None:
        """Redraw the selected tags as chips."""
        self._fill(self.tag_flowbox, [
            TagChip(tag_name=tag, on_remove=self.remove_tag)
            for tag in self.selected_tags
        ])

    def refresh_suggestions(self) -> None:
        """Offer matching tags, or the most-used ones when the entry is empty."""
        self.suggestion_list = suggest_tags(
            self.all_tags,
            self.selected_tags,
            self.entry.get_text(),
            self.num_default_suggestions,
        )
        self._fill(self.tag_suggestion_flowbox, [
            TagChip(tag_name=tag, active=False, on_activate=self.add_tag)
            for tag in self.suggestion_list
        ])

    def _fill(self, flowbox: Gtk.FlowBox, chips: Sequence[Gtk.Widget]) -> None:
        """Replace the chips. Keyboard focus stays at the same place in the
        list, rather than being lost with the chip that was used."""
        index = 0
        while (child := flowbox.get_child_at_index(index)) is not None:
            if child.get_focus_child() is not None or child.has_focus():
                break
            index += 1
        had_focus = child is not None
        flowbox.remove_all()
        for chip in chips:
            flowbox.append(chip)
        flowbox.set_visible(bool(chips))
        self._sync_chips_row()
        if had_focus and chips:
            flowbox.get_child_at_index(min(index, len(chips) - 1)).grab_focus()

    def _sync_chips_row(self) -> None:
        # Without any chips the row would be an empty strip.
        self.chips_row.set_visible(
            self.tag_flowbox.get_visible() or self.tag_suggestion_flowbox.get_visible()
        )

    def on_entry_changed(self, _entry: Adw.EntryRow) -> None:
        self.refresh_suggestions()

    def on_entry_activated(self, _row: Adw.EntryRow) -> None:
        self.add_tag(self.entry.get_text())


class BulkTagChip(Gtk.Box):
    """A tag in the bulk editor. Says on how many scores it is, or what
    will happen to it, and has a button for each thing to do with it."""

    __gtype_name__ = "LeggioBulkTagChip"

    def __init__(
        self,
        tag: BulkTag,
        on_add: Callable[[str], None],
        on_remove: Callable[[str], None],
        on_restore: Callable[[str], None],
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self.tag_name = name = tag.name
        self.set_halign(Gtk.Align.START)
        for css_class in ("card", "tag-chip", "tag-bulk"):
            self.add_css_class(css_class)

        if tag.remove:
            self.add_css_class("tag-removed")
            self._button(f"{name}  ·  remove from all", "edit-undo-symbolic",
                         f"Keep {name} as it is", on_restore)
        elif tag.add and tag.count:
            self.add_css_class("tag-active")
            self._button(f"{name}  ·  add to all", "edit-undo-symbolic",
                         f"Keep {name} as it is", on_restore)
        elif tag.on_all:
            self.add_css_class("tag-active")
            self._button(name, "window-close-symbolic",
                         f"Remove {name} from all", on_remove)
        else:
            self.add_css_class("tag-partial")
            self._button(f"{name}  ·  {tag.count} of {tag.total}", None,
                         f"Add {name} to all", on_add)
            self._button(None, "window-close-symbolic",
                         f"Remove {name} from all", on_remove)

    def _button(self, text: str | None, icon: str | None, tooltip: str,
                action: Callable[[str], None]) -> None:
        button = Gtk.Button()
        button.set_tooltip_text(tooltip)
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        if text is not None:
            content.append(Gtk.Label(label=text, ellipsize=Pango.EllipsizeMode.END))
        if icon is not None:
            content.append(Gtk.Image.new_from_icon_name(icon))
        button.set_child(content)
        button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
        button.connect("clicked", lambda _b: action(self.tag_name))
        self.append(button)


class BulkTagEditor(TagEditor):
    """The tag editor for several scores at once."""

    def __init__(self, bulk: BulkTags, all_tags: Sequence[str]) -> None:
        self.bulk = bulk
        super().__init__(bulk.names, all_tags)

    def _select(self, tags: list[str]) -> None:
        self.bulk.add(tags)

    def remove_tag(self, tag: str) -> None:
        self.bulk.remove(tag)
        self.refresh_tags()
        self.refresh_suggestions()

    def restore_tag(self, tag: str) -> None:
        self.bulk.restore(tag)
        self.refresh_tags()
        self.refresh_suggestions()

    def changes(self) -> tuple[list[str], list[str]]:
        """(tags to add, tags to remove), with text typed but not added."""
        return self.bulk.changes(self.entry.get_text())

    def refresh_tags(self) -> None:
        # Everything shown as a chip already is not suggested as well.
        self.selected_tags = self.bulk.names
        self._fill(self.tag_flowbox, [
            BulkTagChip(tag, on_add=self.add_tag, on_remove=self.remove_tag,
                        on_restore=self.restore_tag)
            for tag in self.bulk.tags
        ])
