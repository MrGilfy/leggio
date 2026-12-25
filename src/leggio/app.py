# SPDX-License-Identifier: GPL-3.0-or-later
"""Application shell: window, navigation, shared services."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402

from . import APP_ID
from .config import DB_PATH, Config, ensure_dirs
from .db import Database
from .inhibit import IdleInhibitor
from .models import Score
from .render import RenderService
from .sandbox import in_flatpak
from .scanner import Scanner, find_same_file, index_file
from .thumbs import ThumbnailWorker
from .ui.dialogs import PreferencesDialog, show_about
from .ui.export_ui import ExportController
from .ui.library import LibraryPage
from .ui.viewer import ViewerPage

log = logging.getLogger(__name__)

STYLE_PATH = Path(__file__).parent / "ui" / "style.css"
ICONS_PATH = Path(__file__).parent / "ui" / "icons"


class AppContext:
    """What the pages need, so they don't reach into the application."""

    def __init__(self, window: "LeggioWindow"):
        self.window = window

    @property
    def db(self) -> Database:
        return self.window.db

    @property
    def config(self) -> Config:
        return self.window.config

    @property
    def scanner(self) -> Scanner:
        return self.window.scanner

    @property
    def thumbs(self) -> ThumbnailWorker:
        return self.window.thumbs

    @property
    def navigation(self) -> Adw.NavigationView:
        return self.window.navigation

    @property
    def render(self) -> RenderService:
        return self.window.render

    @property
    def inhibitor(self) -> IdleInhibitor:
        return self.window.inhibitor

    @property
    def exporter(self) -> ExportController:
        return self.window.exporter

    @property
    def viewer_open(self) -> bool:
        return self.window.viewer_open

    def toast(self, message: str) -> Adw.Toast:
        return self.window.toast(message)

    def open_score(self, score: Score) -> None:
        self.window.open_score(score)

    def open_setlist(self, setlist_id: int, scores: list[Score]) -> None:
        self.window.open_setlist(setlist_id, scores)


class LeggioWindow(Adw.ApplicationWindow):
    __gtype_name__ = "LeggioWindow"

    def __init__(self, application: "LeggioApp"):
        super().__init__(application=application)
        self.set_title("Leggio")
        self.set_default_size(1100, 760)

        self.config = application.config
        self.db = application.db
        self.scanner = Scanner(self.db)
        self.thumbs = ThumbnailWorker(
            self.db, width=int(self.config.get("cache", "thumb_width", 480))
        )
        self.render = RenderService(
            max_bytes=int(self.config.get("cache", "max_pixmap_mb", 256))
            * 1024 * 1024
        )
        self.inhibitor = IdleInhibitor(application)

        self.ctx = AppContext(self)
        self.exporter = ExportController(self.ctx)

        self.navigation = Adw.NavigationView()
        self.library = LibraryPage(self.ctx)
        self.navigation.add(self.library)

        self.navigation.connect("popped", self._on_popped)

        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(self.navigation)
        self.set_content(self.toasts)

        self.connect("close-request", self._on_close)

        self._maximized_before = False
        self._nudge_frames = 0
        self.connect("notify::fullscreened", self._on_fullscreened)

    # ----------------------------------------------------------- fullscreen

    def enter_fullscreen(self) -> None:
        if not self.is_fullscreen():
            self._maximized_before = self.is_maximized()
        self.fullscreen()

    def leave_fullscreen(self) -> None:
        """Back to the window as it was, maximized or not."""
        self.unfullscreen()

    def _on_fullscreened(self, *_args) -> None:
        if self.is_fullscreen():
            return
        if self._maximized_before and not self.is_maximized():
            self.maximize()
        self._maximized_before = False
        self._resend_minimum_size()

    def _resend_minimum_size(self) -> None:
        """Get the maximize button back on KDE Plasma (issue #22).

        KWin works out whether a window can be maximized only when its
        minimum size changes, and says no while it is fullscreen. The viewer
        and the library have different minimum sizes, so opening a score
        turns the button off, and leaving fullscreen does not turn it on
        again. Asking for one more pixel, for a moment, makes KWin look again.
        """
        if self._nudge_frames:
            return
        # libadwaita asks for a minimum of its own, so put back what was there.
        request = self.get_size_request()
        minimum = self.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        self.set_size_request(minimum + 1, request.height)
        # Long enough for the larger size to be laid out and sent.
        self._nudge_frames = 3
        self.add_tick_callback(self._on_nudge_frame, request)

    def _on_nudge_frame(self, _window, _clock, request) -> bool:
        self._nudge_frames -= 1
        if self._nudge_frames:
            return True
        self.set_size_request(request.width, request.height)
        return False

    @property
    def viewer_open(self) -> bool:
        return isinstance(self.navigation.get_visible_page(), ViewerPage)

    def toast(self, message: str) -> Adw.Toast:
        toast = Adw.Toast.new(message)
        self.toasts.add_toast(toast)
        return toast

    def _push_viewer(self, page: ViewerPage) -> None:
        # A library toast must not sit on top of the score.
        self.library.dismiss_scan_toast()
        self.exporter.hide_progress()
        self.navigation.push(page)

    def _on_popped(self, _view, page) -> None:
        # Returning from the viewer: last-opened and any crop or rotation
        # change need to reach the library's model.
        if isinstance(page, ViewerPage):
            self.library.reload()

    def open_score(self, score: Score) -> None:
        if score.missing:
            self.toast(f"File not found: {score.path}")
            return
        if not Path(score.path).exists():
            # Flagged only on the next scan, but do not pretend it opened.
            self.db.update_score(score.id, missing=True)
            self.library.reload()
            self.toast(f"File not found: {score.path}")
            return
        self._push_viewer(ViewerPage(self.ctx, [score], score.title))

    def open_path(self, path: Path) -> None:
        """Open a PDF given on the command line or by a file manager."""
        try:
            path = path.expanduser().resolve()
        except OSError:
            pass
        if not path.is_file():
            if in_flatpak():
                # The sandbox sees only files shared through a portal. A path
                # typed after `flatpak run` is not, unless --file-forwarding
                # is used, as the desktop entry does.
                log.info(
                    "%s is not visible inside the Flatpak; open it with "
                    "flatpak run --file-forwarding %s @@ FILE @@",
                    path, APP_ID,
                )
                self.toast(f"Can't open {path.name}: Leggio has no access to it")
            else:
                self.toast(f"File not found: {path}")
            return

        scores = self.db.all_scores()
        score = next((s for s in scores if s.path == str(path)), None)
        if score is None:
            score = find_same_file(path, scores)
        if score is None:
            # Not in a scanned folder: index it anyway so it behaves like
            # any other score, reading position included.
            score_id = index_file(self.db, path, self.config.directories)
            if score_id is None:
                self.toast(f"Could not open {path.name}")
                return
            score = self.db.get_score(score_id)
            self.library.reload()
        elif score.missing:
            # Scans flag files outside the library folders as missing, but
            # this one is right here.
            self.db.update_score(score.id, missing=False)
            score.missing = False
            self.library.reload()
        if score is not None:
            self.open_score(score)

    def open_setlist(self, setlist_id: int, scores: list[Score]) -> None:
        setlist = next(
            (s for s in self.db.all_setlists() if s.id == setlist_id), None
        )
        name = setlist.name if setlist else "Setlist"
        self._push_viewer(ViewerPage(self.ctx, scores, name))

    def _on_close(self, *_args) -> bool:
        self.scanner.cancel()
        self.exporter.cancel()
        self.thumbs.stop()
        self.render.shutdown()
        self.inhibitor.uninhibit()
        return False


class LeggioApp(Adw.Application):
    __gtype_name__ = "LeggioApp"

    def __init__(self):
        super().__init__(
            application_id=APP_ID,
            # Registered as a PDF handler in the desktop entry, so it has
            # to actually accept files rather than ignoring the argument.
            flags=Gio.ApplicationFlags.HANDLES_OPEN,
        )
        self.config: Config
        self.db: Database
        self.window: LeggioWindow | None = None

        for name, handler, accels in (
            ("rescan", self._on_rescan, ["<Control>r", "F5"]),
            ("preferences", self._on_preferences, ["<Control>comma"]),
            ("about", self._on_about, []),
            ("quit", self._on_quit, ["<Control>q"]),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", handler)
            self.add_action(action)
            if accels:
                self.set_accels_for_action(f"app.{name}", accels)

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        ensure_dirs()
        self.config = Config.load()
        self.db = Database(DB_PATH)
        display = Gdk.Display.get_default()
        if display is not None:
            # Bundled viewer icons, so the overlay bars don't depend on the theme.
            Gtk.IconTheme.get_for_display(display).add_search_path(str(ICONS_PATH))
        self._load_style()

    def do_activate(self) -> None:
        if self.window is None:
            self.window = LeggioWindow(self)
            # Scan on first show: the library should be current without the
            # user having to ask for it.
            self.window.library.start_scan()
        self.window.present()

    def do_open(self, files, _n_files, _hint) -> None:
        self.do_activate()
        if self.window is None:
            return
        for file in files:
            path = file.get_path()
            if path:
                self.window.open_path(Path(path))
                break   # one window, one score

    def do_shutdown(self) -> None:
        try:
            self.db.close()
        except Exception:
            log.exception("error closing database")
        Adw.Application.do_shutdown(self)

    def _load_style(self) -> None:
        display = Gdk.Display.get_default()
        if display is None:
            return
        try:
            provider = Gtk.CssProvider()
            provider.load_from_string(STYLE_PATH.read_text(encoding="utf-8"))
        except OSError as exc:
            log.warning("could not load stylesheet: %s", exc)
            return
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _on_rescan(self, *_args) -> None:
        if self.window:
            self.window.library.start_scan()

    def _on_preferences(self, *_args) -> None:
        if not self.window:
            return
        dialog = PreferencesDialog(
            self.config, self.db,
            on_changed=self.window.library.start_scan,
            on_tags_changed=self.window.library.reload,
        )
        dialog.present(self.window)

    def _on_about(self, *_args) -> None:
        if self.window:
            show_about(self.window)

    def _on_quit(self, *_args) -> None:
        self.quit()


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    return LeggioApp().run(argv if argv is not None else sys.argv)
