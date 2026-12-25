# SPDX-License-Identifier: GPL-3.0-or-later
"""One tile in the library grid."""

from __future__ import annotations

import logging
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango  # noqa: E402

from .store import ScoreObject
from .tags import CardTags

log = logging.getLogger(__name__)

THUMB_HEIGHT = 300
CARD_WIDTH = 250


class ScoreCard(Gtk.Box):
    """Reused by the GridView factory, so all per-item state is set up in
    bind() and torn down again in unbind()."""

    __gtype_name__ = "LeggioScoreCard"

    def __init__(self, on_context: Optional[Callable] = None,
                 on_select: Optional[Callable] = None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add_css_class("score-card")
        self._object: Optional[ScoreObject] = None
        self._list_item: Optional[Gtk.ListItem] = None
        self._handlers: list[int] = []
        self._on_context = on_context
        self._on_select = on_select

        overlay = Gtk.Overlay()

        self._stack = Gtk.Stack()
        self._stack.set_size_request(CARD_WIDTH, THUMB_HEIGHT)

        placeholder = Gtk.Image.new_from_icon_name("text-x-generic-symbolic")
        placeholder.set_pixel_size(48)
        placeholder.add_css_class("card-thumb-placeholder")
        self._stack.add_named(placeholder, "placeholder")

        self._picture = Gtk.Picture()
        self._picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        self._picture.set_can_shrink(True)
        self._picture.add_css_class("card-thumb")
        self._stack.add_named(self._picture, "thumb")

        overlay.set_child(self._stack)

        self._pages = Gtk.Label()
        self._pages.add_css_class("card-badge")
        self._pages.set_halign(Gtk.Align.END)
        self._pages.set_valign(Gtk.Align.END)
        overlay.add_overlay(self._pages)

        self._missing = Gtk.Label(label="Missing")
        self._missing.add_css_class("card-badge")
        self._missing.add_css_class("missing")
        self._missing.set_halign(Gtk.Align.START)
        self._missing.set_valign(Gtk.Align.START)
        self._missing.set_visible(False)
        overlay.add_overlay(self._missing)

        self._check = Gtk.Image.new_from_icon_name("object-select-symbolic")
        self._check.add_css_class("card-check")
        self._check.set_halign(Gtk.Align.END)
        self._check.set_valign(Gtk.Align.START)
        self._check.set_visible(False)
        overlay.add_overlay(self._check)

        # A card with fewer lines of text than its neighbours keeps the space
        # below them. The picture would take it, being larger than shown.
        self.append(Adw.Clamp(
            orientation=Gtk.Orientation.VERTICAL,
            maximum_size=THUMB_HEIGHT, tightening_threshold=THUMB_HEIGHT,
            vexpand=False, child=overlay,
        ))

        self._title = Gtk.Label(xalign=0.0)
        self._title.add_css_class("card-title")
        self._title.set_ellipsize(Pango.EllipsizeMode.END)
        self._title.set_lines(2)
        self._title.set_wrap(True)
        self._title.set_max_width_chars(1)
        self.append(self._title)

        self._composer = Gtk.Label(xalign=0.0)
        self._composer.add_css_class("dim-label")
        self._composer.add_css_class("card-subtitle")
        self._composer.set_ellipsize(Pango.EllipsizeMode.END)
        self._composer.set_max_width_chars(1)
        self.append(self._composer)

        self._tags = CardTags()
        self.append(self._tags)

        # Right-click opens the menu. Ctrl+click and a long press on a
        # touchscreen select; the selection bar has the menu for touch.
        secondary = Gtk.GestureClick.new()
        secondary.set_button(Gdk.BUTTON_SECONDARY)
        secondary.connect("pressed", self._on_secondary)
        self.add_controller(secondary)

        primary = Gtk.GestureClick.new()
        primary.set_button(Gdk.BUTTON_PRIMARY)
        primary.connect("pressed", self._on_primary)
        self.add_controller(primary)

        long_press = Gtk.GestureLongPress.new()
        long_press.set_touch_only(True)
        long_press.connect("pressed", self._on_long_press)
        self.add_controller(long_press)

    # ------------------------------------------------------------- binding

    def bind(self, obj: ScoreObject, list_item: Gtk.ListItem) -> None:
        self._object = obj
        self._list_item = list_item
        self._handlers = [
            obj.connect("changed", lambda _o: self._refresh()),
            obj.connect("selection-changed", lambda _o: self._refresh_selection()),
        ]
        self._refresh()
        self._refresh_selection()

    def unbind(self) -> None:
        if self._object is not None:
            for handler in self._handlers:
                self._object.disconnect(handler)
        self._handlers = []
        self._object = None
        self._list_item = None

    @property
    def object(self) -> Optional[ScoreObject]:
        return self._object

    def _refresh_selection(self) -> None:
        if self._object is None:
            return
        self._check.set_visible(self._object.selecting)
        if self._object.selected:
            self.add_css_class("selected")
        else:
            self.remove_css_class("selected")
        # For screen readers. Through the Gtk.ListItem: its widget, this
        # card's parent, is still being built when the card is bound, and
        # touching it from Python then destroys it.
        label = self._object.score.title
        if self._object.selecting:
            label += ", selected" if self._object.selected else ", not selected"
        self._list_item.set_accessible_label(label)

    def _refresh(self) -> None:
        if self._object is None:
            return
        score = self._object.score

        self._title.set_text(score.title)
        self._title.set_tooltip_text(f"{score.title}\n{score.path}")

        self._composer.set_text(score.composer or "")
        self._composer.set_visible(bool(score.composer))
        self._tags.set_tags(score.tags)

        if score.page_count:
            self._pages.set_text(
                "1 page" if score.page_count == 1 else f"{score.page_count} pages"
            )
            self._pages.set_visible(True)
        else:
            self._pages.set_visible(False)

        self._missing.set_visible(score.missing)
        if score.missing:
            self.add_css_class("is-missing")
            self.set_tooltip_text(f"File not found:\n{score.path}")
        else:
            self.remove_css_class("is-missing")
            self.set_tooltip_text(None)

        thumb = self._object.thumb
        if thumb:
            try:
                texture = Gdk.Texture.new_from_filename(thumb)
            except GLib.Error as exc:
                log.debug("bad thumbnail %s: %s", thumb, exc)
                self._stack.set_visible_child_name("placeholder")
            else:
                self._picture.set_paintable(texture)
                self._stack.set_visible_child_name("thumb")
        else:
            self._stack.set_visible_child_name("placeholder")

    # ------------------------------------------------------------- context

    def _on_secondary(self, gesture, n_press, x, y) -> None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._show_context(x, y)

    def _on_primary(self, gesture, _n_press, _x, _y) -> None:
        # Anything but Ctrl+click is left to the grid, which activates.
        if gesture.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self._select()

    def _on_long_press(self, gesture, _x, _y) -> None:
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self._select()

    def _select(self) -> None:
        if self._on_select and self._object is not None:
            self._on_select(self._object)

    def _show_context(self, x: float, y: float) -> None:
        if self._on_context and self._object is not None:
            self._on_context(self, self._object, x, y)
