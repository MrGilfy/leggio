# SPDX-License-Identifier: GPL-3.0-or-later
"""Dialogs: metadata editing, setlist assignment, preferences, about."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .. import APP_ID, __version__
from ..config import (
    Config,
    clamp_preload,
    preload_choices,
    preload_label,
    timeout_choices,
    timeout_label,
)
from ..db import Database
from ..folder_tags import FolderTags, missing_tags, replace_folder, suggested_tags
from ..models import Score
from ..pdf import clean_title
from ..sandbox import display_path, folder_name
from ..scanner import is_reachable
from ..tags import BulkTags, merge_tags, names_by_use
from .tags import BulkTagEditor, TagEditor

log = logging.getLogger(__name__)


def choose_folder(
    parent: Optional[Gtk.Window],
    on_chosen: Callable[[Path], None],
    *,
    title: str = "Add Library Folder",
    initial: Optional[Path] = None,
) -> None:
    """Ask for a folder. Inside a Flatpak this is the file chooser portal,
    and picking a folder is what gives Leggio access to it."""
    dialog = Gtk.FileDialog()
    dialog.set_title(title)
    if initial is not None:
        # Outside the sandbox's view, but the portal opens the chooser there.
        dialog.set_initial_folder(Gio.File.new_for_path(str(initial)))

    def finished(dialog, result) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except Exception:
            return  # cancelled
        if folder is None:
            return
        local = folder.get_path()
        if local is None:
            # A network location with no local mount (no gvfs-fuse).
            log.warning("cannot add %s: it has no local path", folder.get_uri())
            return
        on_chosen(Path(local))

    dialog.select_folder(parent, None, finished)


class MetadataDialog(Adw.Dialog):
    """Edit title, composer and tags.

    These live only in the database - the PDF on disk is never modified.
    """

    __gtype_name__ = "LeggioMetadataDialog"

    def __init__(self, db: Database, score: Score, on_saved: Callable[[int], None]):
        super().__init__()
        self.db = db
        self.score = score
        self.on_saved = on_saved

        self.set_title("Edit Score")
        self.set_content_width(460)

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._on_save)

        header = Adw.HeaderBar()
        header.pack_start(cancel)
        header.pack_end(save)
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        group = Adw.PreferencesGroup()

        self.title_row = Adw.EntryRow(title="Title")
        self.title_row.set_text(score.title)
        group.add(self.title_row)

        reset = Gtk.Button.new_from_icon_name("edit-undo-symbolic")
        reset.set_tooltip_text("Reset to file name")
        reset.set_valign(Gtk.Align.CENTER)
        reset.add_css_class("flat")
        reset.connect(
            "clicked",
            lambda _b: self.title_row.set_text(clean_title(Path(score.path))),
        )
        self.title_row.add_suffix(reset)

        self.composer_row = Adw.EntryRow(title="Composer")
        self.composer_row.set_text(score.composer or "")
        group.add(self.composer_row)

        self.tag_editor = TagEditor(
            list(score.tags), names_by_use(self.db.all_tags())
        )
        self.tag_editor.add_to(group)

        info = Adw.ActionRow(title="File")
        info.set_subtitle(display_path(score.path))
        info.set_subtitle_selectable(True)
        info.add_css_class("property")
        group.add(info)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_margin_top(12)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.append(group)

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(box)
        self.set_child(view)

        self.set_default_widget(save)

    def _on_save(self, _button) -> None:
        default_title = clean_title(Path(self.score.path))
        title = self.title_row.get_text().strip() or default_title
        composer = self.composer_row.get_text().strip() or None

        fields: dict = {"title": title}
        # A title other than the cleaned filename is the user's: lock it
        # against rescans. Typing the filename back in (reset) unlocks it.
        fields["title_locked"] = title != default_title
        if composer != self.score.composer:
            fields["composer"] = composer
            fields["composer_locked"] = True

        self.db.update_score(self.score.id, **fields)

        tags = [t.strip() for t in self.tag_editor.get_tags()]
        self.db.set_tags(self.score.id, [t for t in tags if t])

        self.on_saved(self.score.id)
        self.close()


class BulkTagsDialog(Adw.Dialog):
    """Edit the tags of several scores at once.

    Hands over what to add and what to remove, so the tags nobody touched
    are not written at all.
    """

    __gtype_name__ = "LeggioBulkTagsDialog"

    def __init__(self, db: Database, scores: list[Score],
                 on_save: Callable[[list[str], list[str]], None]):
        super().__init__()
        self.on_save = on_save

        self.set_title("Edit Tags")
        self.set_content_width(460)

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        save = Gtk.Button(label="Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._on_save)

        header = Adw.HeaderBar()
        header.pack_start(cancel)
        header.pack_end(save)
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        self.tag_editor = BulkTagEditor(
            BulkTags(score.tags for score in scores), names_by_use(db.all_tags())
        )
        count = "1 score" if len(scores) == 1 else f"{len(scores)} scores"
        group = Adw.PreferencesGroup(
            title=count,
            description="Tags you don't change stay as they are on every score.",
        )
        self.tag_editor.add_to(group)
        group.set_margin_top(12)
        group.set_margin_bottom(18)
        group.set_margin_start(18)
        group.set_margin_end(18)

        # Many scores can have many different tags.
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        # Room for a few more rows of chips: the dialog does not grow with them.
        scroller.set_min_content_height(320)
        scroller.set_child(group)

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(scroller)
        self.set_child(view)

    def _on_save(self, _button) -> None:
        add, remove = self.tag_editor.changes()
        if add or remove:
            self.on_save(add, remove)
        self.close()


class SetlistDialog(Adw.Dialog):
    """Add a score to an existing setlist, or to a brand new one."""

    __gtype_name__ = "LeggioSetlistDialog"

    def __init__(self, db: Database, score: Score, on_done: Callable[[], None]):
        super().__init__()
        self.db = db
        self.score = score
        self.on_done = on_done

        self.set_title("Add to Setlist")
        self.set_content_width(420)

        header = Adw.HeaderBar()
        close = Gtk.Button(label="Close")
        close.connect("clicked", lambda _b: self.close())
        header.pack_start(close)
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(12)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        new_group = Adw.PreferencesGroup(title="New setlist")
        self.name_row = Adw.EntryRow(title="Name")
        self.name_row.connect("entry-activated", lambda _r: self._create())
        create = Gtk.Button.new_from_icon_name("list-add-symbolic")
        create.set_valign(Gtk.Align.CENTER)
        create.add_css_class("flat")
        create.connect("clicked", lambda _b: self._create())
        self.name_row.add_suffix(create)
        new_group.add(self.name_row)
        box.append(new_group)

        self.existing_group = Adw.PreferencesGroup(title="Existing setlists")
        box.append(self.existing_group)
        self._rows: list[Adw.ActionRow] = []
        self._populate()

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(box)
        self.set_child(view)

    def _populate(self) -> None:
        for row in self._rows:
            self.existing_group.remove(row)
        self._rows.clear()

        setlists = self.db.all_setlists()
        if not setlists:
            row = Adw.ActionRow(title="No setlists yet")
            row.set_sensitive(False)
            self.existing_group.add(row)
            self._rows.append(row)
            return

        for setlist in setlists:
            row = Adw.ActionRow(title=setlist.name)
            row.set_subtitle(
                "1 score" if setlist.item_count == 1 else f"{setlist.item_count} scores"
            )
            row.set_activatable(True)
            row.connect("activated", self._on_pick, setlist.id)
            row.add_suffix(Gtk.Image.new_from_icon_name("list-add-symbolic"))
            self.existing_group.add(row)
            self._rows.append(row)

    def _create(self) -> None:
        name = self.name_row.get_text().strip()
        if not name:
            return
        setlist_id = self.db.create_setlist(name)
        self.db.add_to_setlist(setlist_id, self.score.id)
        self.on_done()
        self.close()

    def _on_pick(self, _row, setlist_id: int) -> None:
        self.db.add_to_setlist(setlist_id, self.score.id)
        self.on_done()
        self.close()


class FolderTagsDialog(Adw.Dialog):
    """The tags a library folder gives to the new scores found in it."""

    __gtype_name__ = "LeggioFolderTagsDialog"

    def __init__(self, db: Database, folder: Path, rule: FolderTags,
                 on_save: Callable[[FolderTags], None], *, adding: bool = False):
        super().__init__()
        self.on_save = on_save

        self.set_title("Add Folder" if adding else "Folder Tags")
        self.set_content_width(460)

        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda _b: self.close())
        save = Gtk.Button(label="Add" if adding else "Save")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._on_save)

        header = Adw.HeaderBar()
        header.pack_start(cancel)
        header.pack_end(save)
        header.set_show_end_title_buttons(False)
        header.set_show_start_title_buttons(False)

        self.tag_editor = TagEditor(rule.tags, names_by_use(db.all_tags()))
        name = folder_name(folder) or display_path(folder)
        group = Adw.PreferencesGroup(
            title=GLib.markup_escape_text(name),
            description="New scores found in this folder get these tags.",
        )
        self.tag_editor.add_to(group)

        self.subfolders_row = Adw.SwitchRow(
            title="Use subfolder names as tags",
            subtitle="A score in the subfolder “Bach” gets the tag “Bach”",
            active=rule.subfolders,
        )
        subfolders = Adw.PreferencesGroup()
        subfolders.add(self.subfolders_row)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.set_margin_top(12)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)
        box.append(group)
        box.append(subfolders)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_propagate_natural_height(True)
        # Room for a few more rows of chips: the dialog does not grow with them.
        scroller.set_min_content_height(320)
        scroller.set_child(box)

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(scroller)
        self.set_child(view)

    def _on_save(self, _button) -> None:
        rule = FolderTags(
            tuple(self.tag_editor.get_tags()), self.subfolders_row.get_active()
        )
        self.close()
        self.on_save(rule)


class PreferencesDialog(Adw.PreferencesDialog):
    """Library folders and viewer settings."""

    __gtype_name__ = "LeggioPreferencesDialog"

    def __init__(self, config: Config, db: Database,
                 on_changed: Callable[[], None],
                 on_tags_changed: Callable[[], None]):
        super().__init__()
        self.config = config
        self.db = db
        self.on_changed = on_changed
        self.on_tags_changed = on_tags_changed

        page = Adw.PreferencesPage(title="Library", icon_name="folder-symbolic")
        self.folder_group = Adw.PreferencesGroup(
            title="Folders",
            description="Scanned recursively for PDF files. New scores get "
                        "the tags of their folder.",
        )

        add = Gtk.Button.new_from_icon_name("list-add-symbolic")
        add.set_valign(Gtk.Align.CENTER)
        add.add_css_class("flat")
        add.set_tooltip_text("Add folder")
        add.connect("clicked", self._on_add)
        self.folder_group.set_header_suffix(add)

        page.add(self.folder_group)
        self.add(page)

        self._rows: list[Adw.ActionRow] = []
        self._populate()

        self.add(self._build_viewer_page())

    def _build_viewer_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(
            title="Viewer", icon_name="leggio-whole-page-symbolic"
        )
        group = Adw.PreferencesGroup(title="Top Bar")
        timeout = float(self.config.get("viewer", "overlay_timeout"))
        group.add(self._choice_row(
            "overlay_timeout",
            "Hide after",
            "How long the bar with the viewer's buttons stays on screen",
            [(timeout_label(s), s) for s in timeout_choices(timeout)],
            max(timeout, 0.0),
        ))
        page.add(group)

        group = Adw.PreferencesGroup(title="Pages")
        preload = clamp_preload(self.config.get("viewer", "preload_pages"))
        group.add(self._choice_row(
            "preload_pages",
            "Prepare in advance",
            "Pages ahead and behind. More helps on slow devices.",
            [(preload_label(n), n) for n in preload_choices(preload)],
            preload,
        ))
        page.add(group)
        return page

    def _choice_row(self, key: str, title: str, subtitle: str,
                    choices: list[tuple[str, float]], current: float) -> Adw.ComboRow:
        """A drop-down that saves one [viewer] setting."""
        row = Adw.ComboRow(title=title, subtitle=subtitle)
        row.set_model(Gtk.StringList.new([label for label, _value in choices]))
        values = [value for _label, value in choices]
        row.set_selected(values.index(current))

        def selected(row, _pspec) -> None:
            self.config.set("viewer", key, values[row.get_selected()])
            self.config.save()

        row.connect("notify::selected", selected)
        return row

    def _populate(self) -> None:
        for row in self._rows:
            self.folder_group.remove(row)
        self._rows.clear()

        directories = self.config.directories
        if not directories:
            row = Adw.ActionRow(title="No folders configured")
            row.set_subtitle("Add one to build your library.")
            row.set_sensitive(False)
            self.folder_group.add(row)
            self._rows.append(row)
            return

        rules = self.db.folder_tags()
        for directory in directories:
            shown = display_path(directory)
            # Not markup: a folder may be called "Rock & Pop".
            row = Adw.ActionRow(use_markup=False)
            row.set_title(folder_name(directory) or shown)
            rule = rules.get(str(directory), FolderTags())
            given = [*rule.tags, *(["subfolder names"] if rule.subfolders else [])]
            tags_line = f"\nTags: {', '.join(given)}" if given else ""
            row.set_subtitle(shown + tags_line)
            edit = Gtk.Button.new_from_icon_name("document-edit-symbolic")
            edit.set_valign(Gtk.Align.CENTER)
            edit.add_css_class("flat")
            edit.set_tooltip_text("Tags for new scores in this folder")
            edit.connect("clicked", self._on_edit_tags, directory)
            row.add_suffix(edit)
            row.set_activatable_widget(edit)
            if not is_reachable(directory):
                row.set_subtitle(f"{shown}  —  can't be opened{tags_line}")
                row.add_css_class("error")
                again = Gtk.Button.new_from_icon_name("document-open-symbolic")
                again.set_valign(Gtk.Align.CENTER)
                again.add_css_class("flat")
                again.set_tooltip_text("Choose this folder again")
                again.connect("clicked", self._on_choose_again, directory)
                row.add_suffix(again)
            remove = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            remove.set_valign(Gtk.Align.CENTER)
            remove.add_css_class("flat")
            remove.set_tooltip_text("Remove folder")
            remove.connect("clicked", self._on_remove, directory)
            row.add_suffix(remove)
            self.folder_group.add(row)
            self._rows.append(row)

    def _on_add(self, _button) -> None:
        choose_folder(self.get_root(), self._on_folder_chosen)

    def _on_folder_chosen(self, path: Path) -> None:
        if path in self.config.directories:
            return

        def add(rule: FolderTags) -> None:
            # The tags first: the scan gives them to what it finds.
            self.db.set_folder_tags(path, rule)
            self.config.directories = [*self.config.directories, path]
            self.config.save()
            self._populate()
            self._offer_existing(path, rule, FolderTags())
            self.on_changed()

        FolderTagsDialog(
            self.db, path, FolderTags(tuple(suggested_tags(path))), add, adding=True
        ).present(self)

    def _on_edit_tags(self, _button, directory: Path) -> None:
        old = self.db.folder_tags().get(str(directory), FolderTags())

        def save(rule: FolderTags) -> None:
            if rule == old:
                return
            self.db.set_folder_tags(directory, rule)
            self._populate()
            self._offer_existing(directory, rule, old)

        FolderTagsDialog(self.db, directory, old, save).present(self)

    def _offer_existing(self, directory: Path, new: FolderTags,
                        old: FolderTags) -> None:
        """Ask whether scores already in a folder should get its new tags."""
        # A score whose file is gone is not shown anywhere; don't count it.
        scores = [s for s in self.db.all_scores()
                  if not s.missing or Path(s.path).exists()]
        plan = missing_tags(scores, str(directory), new, old)
        if not plan:
            return
        count = "1 score" if len(plan) == 1 else f"{len(plan)} scores"
        names = merge_tags([], [tag for tags in plan.values() for tag in tags])
        listed = ", ".join(names[:5]) + (
            f" and {len(names) - 5} more" if len(names) > 5 else ""
        )
        dialog = Adw.AlertDialog(
            heading="Add Tags to Existing Scores?",
            body=f"{count} already in “{folder_name(directory) or 'this folder'}” "
                 f"can get the new tags too: {listed}. "
                 "The tags they have now are kept.",
        )
        dialog.add_response("cancel", "Don't Add")
        dialog.add_response("add", f"Add to {count.title()}")
        dialog.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_close_response("cancel")

        def answered(_dialog, response: str) -> None:
            if response == "add" and self.db.add_tags(plan):
                self.on_tags_changed()

        dialog.connect("response", answered)
        dialog.present(self)

    def _on_choose_again(self, _button, directory: Path) -> None:
        def chosen(path: Path) -> None:
            replace_folder(self.config, self.db, directory, path)
            self._populate()
            self.on_changed()

        choose_folder(self.get_root(), chosen, title="Choose Library Folder",
                      initial=directory)

    def _on_remove(self, _button, directory: Path) -> None:
        directories = [d for d in self.config.directories if d != directory]
        self.config.directories = directories
        self.config.save()
        self.db.set_folder_tags(directory, FolderTags())
        self._populate()
        self.on_changed()


def show_about(parent: Gtk.Widget) -> None:
    about = Adw.AboutDialog(
        application_name="Leggio",
        application_icon=APP_ID,
        developer_name="Leggio",
        version=__version__,
        comments="A sheet music viewer built for use at arm's length.",
        license_type=Gtk.License.GPL_3_0,
    )
    about.present(parent)
