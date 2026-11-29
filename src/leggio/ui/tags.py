# SPDX-License-Identifier: GPL-3.0-or-later
"""Tag editor row: selected tags as chips, with suggestions from the library."""

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gtk

from ..tags import merge_tags, parse_tags, suggest_tags


class TagChip(Gtk.Button):
    """A tag shown as a clickable chip: add it, or remove it when selected."""

    def __init__(self, tag_name, on_remove=None, active=True, on_activate=None):
        super().__init__()
        self.tag_name = tag_name
        self.active = active

        self.add_css_class("card")
        self.add_css_class("tag-chip")

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)

        label = Gtk.Label(label=tag_name)
        label.set_margin_start(10)
        label.set_margin_top(2)
        label.set_margin_bottom(2)
        box.append(label)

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

    def __init__(
        self,
        current_tags=None,
        all_tags=None,
        num_default_suggestions=3,
        **kwargs,
    ):
        super().__init__(**kwargs)

        self.selected_tags = list(current_tags or [])
        self.all_tags = list(all_tags or [])
        self.num_default_suggestions = num_default_suggestions

        self.main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.set_child(self.main_box)

        self.entry = Adw.EntryRow(title="Add tags...")
        self.entry.set_hexpand(True)
        self.entry.connect('changed', self.on_entry_changed)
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

        # Enter adds the tag being typed; Tab reaches the suggestion chips.
        key_controller = Gtk.EventControllerKey()
        key_controller.connect('key-pressed', self.on_key_pressed)
        key_controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self.entry.add_controller(key_controller)

        self.refresh_suggestions()
        self.refresh_tags()

    def get_tags(self):
        """Selected tags plus any text typed but not yet added."""
        return merge_tags(self.selected_tags, parse_tags(self.entry.get_text()))

    def add_tag(self, tag):
        """Add comma-separated tags from the entry or a suggestion chip."""
        tags = parse_tags(tag)
        if tags:
            self.selected_tags = merge_tags(self.selected_tags, tags)
            self.refresh_tags()
        self.entry.set_text("")
        self.refresh_suggestions()

    def remove_tag(self, tag):
        """Remove a selected tag, ignoring case."""
        self.selected_tags = [
            name for name in self.selected_tags if name.casefold() != tag.casefold()
        ]
        self.refresh_tags()
        self.refresh_suggestions()

    def refresh_tags(self):
        """Redraw the selected tags as chips."""
        self.tag_flowbox.remove_all()
        for tag in self.selected_tags:
            chip = TagChip(tag_name=tag, on_remove=self.remove_tag)
            self.tag_flowbox.append(chip)

        self.tag_flowbox.set_visible(bool(self.selected_tags))

    def refresh_suggestions(self):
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

    def on_entry_changed(self, entry):
        self.refresh_suggestions()

    def on_key_pressed(self, controller, keyval, keycode, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.add_tag(self.entry.get_text())
            return True
        return False
