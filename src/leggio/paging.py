# SPDX-License-Identifier: GPL-3.0-or-later
"""Page turns through one score or a setlist.

A screen shows `step` pages at a time: one, or two in a spread. Every
score starts a screen of its own, so the last screen of a score with an
odd page count holds a single page, and the next score opens on its
first page rather than being paired with it.
"""

from __future__ import annotations

from typing import Optional, Sequence

# In the automatic mode a spread is used while its pages are drawn at
# least this large compared with one page on its own. Two upright pages
# on a wide screen lose nothing, or a few percent on a 4:3 one; two
# landscape pages would each shrink to about half.
SPREAD_MIN_SCALE = 0.75


def spread_suits(screen: tuple[float, float], page: tuple[float, float],
                 gap: float = 0.0) -> bool:
    """Whether a wide screen should show two of these pages side by side.

    `page` is the page as drawn, cropped and rotated; only its proportions
    matter. Never on an upright screen.
    """
    screen_w, screen_h = screen
    page_w, page_h = page
    if screen_w <= screen_h or min(screen_h, page_w, page_h) <= 0:
        return False
    single = min(screen_h / page_h, screen_w / page_w)
    double = min(screen_h / page_h, (screen_w - gap) / 2 / page_w)
    return double >= SPREAD_MIN_SCALE * single


def shows_spread(mode: str, screen: tuple[float, float],
                 page: tuple[float, float], gap: float = 0.0) -> bool:
    """Whether two pages are on screen in this mode: "single" and "double"
    are the player's own choice, "auto" goes by what suits the screen."""
    if mode in ("single", "double"):
        return mode == "double"
    return spread_suits(screen, page, gap)


def score_layout(fit: Optional[str], spread: Optional[str],
                 default_fit: str, default_spread: str) -> tuple[str, str]:
    """The fit ("page" or "width") and the spread mode of a score: what was
    chosen for it, or else the defaults from the settings."""
    if spread not in ("auto", "single", "double"):
        spread = default_spread
    # Older configs and rows say "height" for the whole page.
    return ("width" if (fit or default_fit) == "width" else "page", spread)


def last_screen(count: int, step: int) -> int:
    """The first page of a score's last screen."""
    last = max(count - 1, 0)
    return last - last % max(step, 1)


def turn(index: int, page: int, delta: int, step: int,
         counts: Sequence[int]) -> tuple[int, int]:
    """Where one turn forward (delta 1) or back (-1) lands.

    Takes and returns (score index, page), the page being the first one
    on screen; `counts` is the page count of each score. At either end of
    the setlist the position is returned unchanged.
    """
    step = max(step, 1)
    count = counts[index]
    if delta > 0:
        if page + step < count:
            return (index, page + step)
        if index + 1 < len(counts):
            return (index + 1, 0)
        return (index, page)
    if page - step >= 0:
        return (index, page - step)
    if page > 0:
        # A spread that began on an odd page: the first page is still
        # ahead of the previous score.
        return (index, 0)
    if index > 0:
        return (index - 1, last_screen(counts[index - 1], step))
    return (index, page)


def preload_pages(first: int, last: int, count: int, reach: int,
                  step: int = 1) -> list[int]:
    """The pages to render before they are needed, most urgent first.

    `first` and `last` are the pages on screen. Reaches `reach` pages both
    ways, nearest first and ahead before behind, but never less than the
    `step` pages of a whole screen, unless `reach` is 0.
    """
    if reach <= 0:
        return []
    pages = []
    for distance in range(1, max(reach, step) + 1):
        pages += [last + distance, first - distance]
    return [page for page in pages if 0 <= page < count]
