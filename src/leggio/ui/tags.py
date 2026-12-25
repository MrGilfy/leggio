# SPDX-License-Identifier: GPL-3.0-or-later
"""Tags as chips: the editor rows of the dialogs, and the line on a card."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk, Pango  # noqa: E402

from ..tags import (
    BulkTag,
    BulkTags,
    fit_tags,
    merge_tags,
    parse_tags,
    suggest_tags,
    wrap_tags,
)


def _rectangle(x: int, y: int, width: int, height: int) -> Gdk.Rectangle:
    rectangle = Gdk.Rectangle()
    rectangle.x, rectangle.y = x, y
    rectangle.width, rectangle.height = width, height
    return rectangle


class _WrapLayout(Gtk.LayoutManager):
    """Chips one after the other, like words in a paragraph. A GtkFlowBox
    lines them up in columns, where one long tag leaves room for only one."""

    __gtype_name__ = "LeggioWrapLayout"

    SPACING = 6

    def do_get_request_mode(self, _widget):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def _lines(self, box, width: int):
        """(line height, [(chip, chip width), ...]) for each line."""
        chips = list(box)
        widths = [c.measure(Gtk.Orientation.HORIZONTAL, -1)[1] for c in chips]
        for line in wrap_tags(widths, width, self.SPACING):
            sized = [(chips[i], min(widths[i], width)) for i in line]
            yield max(
                c.measure(Gtk.Orientation.VERTICAL, w)[1] for c, w in sized
            ), sized

    def do_measure(self, box, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            sizes = [c.measure(orientation, -1)[:2] for c in box]
            if not sizes:
                return 0, 0, -1, -1
            natural = sum(n for _m, n in sizes) + self.SPACING * (len(sizes) - 1)
            return max(m for m, _n in sizes), natural, -1, -1
        if for_size < 0:
            for_size = self.do_measure(box, Gtk.Orientation.HORIZONTAL, -1)[1]
        heights = [height for height, _line in self._lines(box, for_size)]
        total = sum(heights) + self.SPACING * max(len(heights) - 1, 0)
        return total, total, -1, -1

    def do_allocate(self, box, width, _height, _baseline):
        y = 0
        for height, line in self._lines(box, width):
            x = 0
            for chip, chip_width in line:
                chip.size_allocate(_rectangle(x, y, chip_width, height), -1)
                x += chip_width + self.SPACING
            y += height + self.SPACING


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
        box.append(Gtk.Label(label=tag_name, ellipsize=Pango.EllipsizeMode.END))
        self.set_child(box)

        if active:
            self.add_css_class("tag-active")
            self.set_tooltip_text(f"Remove {tag_name}")
            box.append(Gtk.Image.new_from_icon_name("window-close-symbolic"))
            if on_remove:
                self.connect("clicked", lambda _btn: on_remove(self.tag_name))
        else:
            self.set_tooltip_text(f"Add {tag_name}")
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
        self.suggestion_box = self._chip_box()
        self.tag_box = self._chip_box()

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.add_css_class("tag-chips")
        box.append(self.suggestion_box)
        box.append(self.tag_box)
        # Not focusable or activatable itself: Tab goes straight to the chips.
        self.chips_row = Adw.PreferencesRow(
            activatable=False, focusable=False, child=box
        )

        self.refresh_suggestions()
        self.refresh_tags()

    @staticmethod
    def _chip_box() -> Gtk.Box:
        box = Gtk.Box()
        box.set_layout_manager(_WrapLayout())
        return box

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
        self._deselect(tag)
        self.refresh_tags()
        self.refresh_suggestions()

    def _deselect(self, tag: str) -> None:
        self.selected_tags = [
            name for name in self.selected_tags if name.casefold() != tag.casefold()
        ]

    def refresh_tags(self) -> None:
        """Redraw the selected tags as chips."""
        self._fill(self.tag_box, [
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
        self._fill(self.suggestion_box, [
            TagChip(tag_name=tag, active=False, on_activate=self.add_tag)
            for tag in self.suggestion_list
        ])

    def _fill(self, box: Gtk.Box, chips: Sequence[Gtk.Widget]) -> None:
        """Replace the chips. Keyboard focus stays at the same place in the
        list, rather than being lost with the chip that was used."""
        old = list(box)
        focused = [i for i, chip in enumerate(old)
                   if chip.has_focus() or chip.get_focus_child() is not None]
        for chip in old:
            box.remove(chip)
        for chip in chips:
            box.append(chip)
        box.set_visible(bool(chips))
        self._sync_chips_row()
        if focused:
            if chips:
                chips[min(focused[0], len(chips) - 1)].child_focus(
                    Gtk.DirectionType.TAB_FORWARD
                )
            else:
                self.entry.grab_focus()

    def _sync_chips_row(self) -> None:
        # Without any chips the row would be an empty strip.
        self.chips_row.set_visible(
            self.tag_box.get_visible() or self.suggestion_box.get_visible()
        )

    def on_entry_changed(self, _entry: Adw.EntryRow) -> None:
        self.refresh_suggestions()

    def on_entry_activated(self, _row: Adw.EntryRow) -> None:
        self.add_tag(self.entry.get_text())


class PartialTagChip(Gtk.Box):
    """A tag that only some of the scores have: its name adds it to all of
    them, its x removes it from all."""

    __gtype_name__ = "LeggioPartialTagChip"

    def __init__(self, tag: BulkTag, on_add: Callable[[str], None],
                 on_remove: Callable[[str], None]) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self.tag_name = tag.name
        self.add_css_class("tag-partial")

        add = Gtk.Button()
        add.set_child(Gtk.Label(label=f"{tag.name} ({tag.count} of {tag.total})",
                                ellipsize=Pango.EllipsizeMode.END))
        add.set_tooltip_text(f"Add {tag.name} to all")
        add.connect("clicked", lambda _b: on_add(self.tag_name))
        self.append(add)

        remove = Gtk.Button.new_from_icon_name("window-close-symbolic")
        remove.set_tooltip_text(f"Remove {tag.name} from all")
        remove.connect("clicked", lambda _b: on_remove(self.tag_name))
        self.append(remove)


class BulkTagEditor(TagEditor):
    """The tag editor for several scores at once."""

    def __init__(self, bulk: BulkTags, all_tags: Sequence[str]) -> None:
        self.bulk = bulk
        super().__init__(bulk.names, all_tags)

    def _select(self, tags: list[str]) -> None:
        self.bulk.add(tags)

    def _deselect(self, tag: str) -> None:
        self.bulk.remove(tag)

    def changes(self) -> tuple[list[str], list[str]]:
        """(tags to add, tags to remove), with text typed but not added."""
        return self.bulk.changes(self.entry.get_text())

    def refresh_tags(self) -> None:
        self.selected_tags = self.bulk.names
        self._fill(self.tag_box, [
            TagChip(tag.name, on_remove=self.remove_tag) if tag.on_all
            else PartialTagChip(tag, on_add=self.add_tag, on_remove=self.remove_tag)
            for tag in self.bulk.tags
        ])


class _CardTagsLayout(Gtk.LayoutManager):
    """Puts as many tags in one line as fit whole, then the rest's number."""

    __gtype_name__ = "LeggioCardTagsLayout"

    SPACING = 4

    def do_get_request_mode(self, _widget):
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, box, orientation, _for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 0, 0, -1, -1         # takes what the card has
        height = max(
            child.measure(orientation, -1)[1] for child in (*box.labels, box.more)
        )
        return height, height, -1, -1

    def do_allocate(self, box, width, height, _baseline):
        horizontal = Gtk.Orientation.HORIZONTAL
        widths = [label.measure(horizontal, -1)[1] for label in box.labels]
        more_width = box.more.measure(horizontal, -1)[1]
        shown = fit_tags(widths, width, self.SPACING, more_width)

        x = 0
        for index, label in enumerate(box.labels):
            label.set_child_visible(index in shown)
            if index in shown:
                label.size_allocate(_rectangle(x, 0, widths[index], height), -1)
                x += widths[index] + self.SPACING

        hidden = len(widths) - len(shown)
        box.more.set_child_visible(hidden > 0)
        if hidden:
            # With no tag in front of it, "+2" would not say of what.
            box.more.set_text(f"+{hidden}" if shown else
                              "1 tag" if hidden == 1 else f"{hidden} tags")
            box.more.size_allocate(
                _rectangle(x, 0, max(width - x, more_width), height), -1
            )


class CardTags(Gtk.Box):
    """A score's tags on its library card: one quiet line, not clickable."""

    __gtype_name__ = "LeggioCardTags"

    def __init__(self) -> None:
        super().__init__()
        self.set_layout_manager(_CardTagsLayout())
        self.labels: list[Gtk.Label] = []
        self._tags: tuple[str, ...] = ()
        # Unlike a label's, an inscription's size does not depend on its
        # text, so the text can be set once it is known what fits.
        self.more = Gtk.Inscription(min_chars=3, nat_chars=3)
        self.more.add_css_class("card-tags-more")
        self.append(self.more)
        self.set_visible(False)

    def set_tags(self, tags: Sequence[str]) -> None:
        if tuple(tags) == self._tags:
            return
        self._tags = tuple(tags)
        for label in self.labels:
            self.remove(label)
        self.labels = []
        for tag in self._tags:
            label = Gtk.Label(label=tag)
            label.add_css_class("card-tag")
            self.insert_child_after(
                label, self.labels[-1] if self.labels else None
            )
            self.labels.append(label)
        self.set_tooltip_text(", ".join(self._tags))
        self.set_visible(bool(self._tags))
