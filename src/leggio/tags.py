# SPDX-License-Identifier: GPL-3.0-or-later
"""Tag editing rules shared by the tag dialogs and their widgets.

The editor deals with three lists: tags already on a score, tags typed into
the entry and tags offered as suggestions. BulkTags does the same for many
scores at once. Keeping these rules here makes them testable without GTK.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Sequence
from dataclasses import dataclass


def parse_tags(text: str) -> list[str]:
    """Split comma-separated text into trimmed, unique tags."""
    tags: list[str] = []
    seen: set[str] = set()
    for part in text.split(","):
        tag = part.strip()
        key = tag.casefold()
        if tag and key not in seen:
            seen.add(key)
            tags.append(tag)
    return tags


def merge_tags(existing: Iterable[str], added: Iterable[str]) -> list[str]:
    """Append tags to `existing`, ignoring blanks and case-insensitive duplicates."""
    tags = list(existing)
    seen = {tag.casefold() for tag in tags}
    for tag in added:
        tag = tag.strip()
        key = tag.casefold()
        if tag and key not in seen:
            seen.add(key)
            tags.append(tag)
    return tags


def suggest_tags(
    all_tags: Iterable[str],
    selected_tags: Iterable[str],
    query: str = "",
    limit: int = 3,
) -> list[str]:
    """Tags to offer beneath the entry.

    With no query, offer the most-used tags: `all_tags` is already ordered by
    use count. With a query, offer only matching tags, never a fallback list.
    Selected tags are excluded either way, ignoring case.
    """
    selected = {tag.casefold() for tag in selected_tags}
    available = [tag for tag in all_tags if tag.casefold() not in selected]
    text = query.strip().casefold()
    if not text:
        return available[:limit]
    return [tag for tag in available if text in tag.casefold()]


def names_by_use(counted: Iterable[tuple[str, int]]) -> list[str]:
    """Tag names from (name, use count) pairs, most used first."""
    return [name for name, _n in sorted(counted, key=lambda t: t[1], reverse=True)]


@dataclass
class BulkTag:
    """One tag in the bulk editor: how many scores have it, and the plan."""

    name: str
    count: int                  # scores that have it now
    total: int                  # scores being edited
    add: bool = False           # put it on every score
    remove: bool = False        # take it off every score

    @property
    def on_all(self) -> bool:
        """Whether every score has it once the changes are saved."""
        return not self.remove and (self.add or self.count == self.total)

    @property
    def on_some(self) -> bool:
        """Left as it is on every score, and not on all of them."""
        return not self.remove and not self.on_all


class BulkTags:
    """Tags of several scores, and what the user wants changed.

    Only additions and removals are kept. A tag nobody touched is in
    neither, so saving leaves it alone on every score.
    """

    def __init__(self, scores_tags: Iterable[Sequence[str]]) -> None:
        self._tags: dict[str, BulkTag] = {}
        lists = [list(tags) for tags in scores_tags]
        for tags in lists:
            for name in merge_tags([], tags):
                tag = self._tags.setdefault(
                    name.casefold(), BulkTag(name, 0, len(lists))
                )
                tag.count += 1
        self.total = len(lists)

    @property
    def tags(self) -> list[BulkTag]:
        """Every tag to show: those on all scores first, then by name, with
        the ones added just now at the end."""
        return sorted(
            self._tags.values(),
            key=lambda t: (t.count == 0, t.count < t.total,
                           t.name.casefold() if t.count else ""),
        )

    @property
    def names(self) -> list[str]:
        return [tag.name for tag in self.tags]

    def add(self, names: Iterable[str]) -> None:
        """Put tags on every score. Undoes a removal."""
        for name in merge_tags([], names):
            tag = self._tags.setdefault(
                name.casefold(), BulkTag(name, 0, self.total)
            )
            tag.remove = False
            tag.add = tag.count < tag.total

    def remove(self, name: str) -> None:
        """Take a tag off every score."""
        tag = self._tags.get(name.casefold())
        if tag is None:
            return
        if tag.count == 0:
            del self._tags[name.casefold()]     # only just added
            return
        tag.add, tag.remove = False, True

    def restore(self, name: str) -> None:
        """Back to how the scores have it now."""
        tag = self._tags.get(name.casefold())
        if tag is None:
            return
        if tag.count == 0:
            del self._tags[name.casefold()]
            return
        tag.add = tag.remove = False

    def changes(self, typed: str = "") -> tuple[list[str], list[str]]:
        """(tags to add, tags to remove), counting text not yet added."""
        final = copy.deepcopy(self)
        final.add(parse_tags(typed))
        return ([tag.name for tag in final.tags if tag.add],
                [tag.name for tag in final.tags if tag.remove])
