# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless start-up check.

Builds the whole UI and shuts it down again. Catches the class of breakage
that only shows up at widget-construction time - a renamed GTK method, a
missing icon, a signal handler with the wrong signature - which importing
the modules alone would not. Pages through two scores as well, because what
a key shows depends on the window.

Needs a display; CI runs it under xvfb.
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
import time
from pathlib import Path

# Sandbox the XDG dirs before importing anything that reads them, so the
# check never touches a real library.
_sandbox = Path(tempfile.mkdtemp(prefix="leggio-smoke-"))
for variable, name in (
    ("XDG_CONFIG_HOME", "config"),
    ("XDG_DATA_HOME", "data"),
    ("XDG_CACHE_HOME", "cache"),
):
    os.environ[variable] = str(_sandbox / name)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from leggio import APP_ID, __version__  # noqa: E402
from leggio.deps import first_missing  # noqa: E402

missing = first_missing()
if missing is not None:
    print(f"dependency missing: {missing}", file=sys.stderr)
    raise SystemExit(1)

import cairo  # noqa: E402
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from leggio.app import LeggioApp  # noqa: E402
from leggio.scanner import index_file  # noqa: E402
from leggio.ui.library import LibraryPage  # noqa: E402

failures: list[str] = []

_UI = Path(__file__).resolve().parent.parent / "src" / "leggio" / "ui"
BUNDLED_ICONS = sorted({
    name
    for source in _UI.glob("*.py")
    for name in re.findall(r"leggio-[a-z0-9-]+-symbolic", source.read_text())
})
# Every icon the UI asks the theme for. Leggio ships hicolor fallbacks for
# the ones GTK and libadwaita do not, so all of them must resolve whatever
# icon theme the desktop uses.
ALL_ICONS = sorted({
    name
    for source in _UI.glob("*.py")
    for name in re.findall(r'"([a-z0-9-]+-symbolic)"', source.read_text())
})

# Keys pressed in a setlist of a score with 5 pages and one with 4, both in
# two-page view, and the pages each key shows.
PAGING = (
    ("Home", [1, 2]), ("Right", [3, 4]), ("Right", [5]),
    ("Right", [1, 2]), ("Right", [3, 4]),
    # End shows the last two pages, and going back the same pairs again.
    ("End", [3, 4]), ("Left", [1, 2]),
    ("Left", [5]), ("Left", [3, 4]), ("Left", [1, 2]),
    # With an odd number of pages the last one stands alone.
    ("End", [5]), ("Left", [3, 4]), ("Left", [1, 2]),
    # D switches to one page at a time.
    ("d", [1]), ("End", [5]), ("Left", [4]),
)


def check_icons() -> None:
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    if not BUNDLED_ICONS:
        failures.append("no bundled icon names found in src/leggio/ui")
    for name in ALL_ICONS:
        if not theme.has_icon(name):
            failures.append(f"icon not found: {name}")


def wait_until(condition, what: str) -> None:
    """Keep the app running until the condition holds."""
    deadline = time.monotonic() + 10
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError(f"waited too long for {what}")
        if not GLib.MainContext.default().iteration(False):
            time.sleep(0.005)


def add_score(pages: int):
    """A score with this many blank pages, added to the library."""
    path = _sandbox / f"{pages} pages.pdf"
    # So narrow that the next pages never fit below, whatever the window.
    surface = cairo.PDFSurface(str(path), 100, 800)
    for _ in range(pages):
        surface.show_page()
    surface.finish()
    return app.db.get_score(index_file(app.db, path))


def check_paging() -> None:
    """Press the keys in PAGING and compare the pages on screen."""
    scores = [add_score(5), add_score(4)]
    for score in scores:
        score.spread_override = "double"
    app.window.open_setlist(0, scores)
    viewer = app.window.navigation.get_visible_page()
    wait_until(lambda: viewer._key_controller, "the viewer to open")
    for name, expected in PAGING:
        viewer._drawn_pages = []
        viewer._key_controller.emit(
            "key-pressed", Gdk.keyval_from_name(name), 0, Gdk.ModifierType(0)
        )
        wait_until(lambda: viewer._drawn_pages, f"the pages after {name}")
        shown = [page + 1 for page in viewer._drawn_pages]
        if shown != expected:
            failures.append(f"{name} showed pages {shown}, not {expected}")
    viewer.close_viewer()
    wait_until(lambda: not viewer._key_controller, "the viewer to close")


def inspect() -> bool:
    window = app.window
    try:
        if window is None:
            failures.append("no window was created")
            return False
        page = app.window.navigation.get_visible_page()
        if not isinstance(page, LibraryPage):
            failures.append(f"expected the library, got {type(page).__name__}")
        if window.get_title() != "Leggio":
            failures.append(f"unexpected window title {window.get_title()!r}")
        print(f"leggio {__version__} ({APP_ID})")
        print(f"  window:    {window.get_title()}")
        print(f"  page:      {type(page).__name__}")
        print(f"  scores:    {window.library.store.n_total}")
        check_icons()
        print(f"  icons:     {len(ALL_ICONS)} found, {len(BUNDLED_ICONS)} bundled")
        check_paging()
        print(f"  paging:    {len(PAGING)} keys pressed")
    except Exception as exc:                      # noqa: BLE001
        failures.append(f"{type(exc).__name__}: {exc}")
    finally:
        app.quit()
    return False


app = LeggioApp()
app.connect("activate", lambda *_: GLib.timeout_add(1200, inspect))
status = app.run([])

if failures:
    for failure in failures:
        print(f"FAIL: {failure}", file=sys.stderr)
    raise SystemExit(1)
if status != 0:
    print(f"FAIL: application exited with {status}", file=sys.stderr)
    raise SystemExit(1)
print("smoke test passed")
