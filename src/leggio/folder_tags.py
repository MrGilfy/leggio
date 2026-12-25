# SPDX-License-Identifier: GPL-3.0-or-later
"""Tags that come from library folders.

A library folder can have tags of its own, which new scores found in it
get, and can use the names of its subfolders as tags too. This decides
which tags those are. When they are given is up to Database.sync_from_scan:
once, when a score first appears in a library folder, so that a tag the
user takes off a score never comes back.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Optional

from .models import Score
from .sandbox import folder_name
from .tags import merge_tags


@dataclass(frozen=True)
class FolderTags:
    """What one library folder gives to its scores."""

    tags: tuple[str, ...] = ()
    subfolders: bool = False        # the names of subfolders are tags as well

    def __bool__(self) -> bool:
        return bool(self.tags) or self.subfolders


def tag_from_name(name: str) -> str:
    """A folder name as a tag. Commas separate tags where they are typed,
    so "Bach, J. S." becomes "Bach J. S."."""
    return " ".join(name.replace(",", " ").split())


def suggested_tags(folder: Path) -> list[str]:
    """What to offer for a folder that is being added: its readable name."""
    tag = tag_from_name(folder_name(folder))
    return [tag] if tag else []


def tags_from_folder(path: str, root: str, rule: FolderTags) -> Optional[list[str]]:
    """The tags a library folder gives a file; None if it is not in there."""
    try:
        inside = PurePath(path).relative_to(root)
    except ValueError:
        return None
    names = [tag_from_name(n) for n in inside.parts[:-1]] if rule.subfolders else []
    return merge_tags([], [*rule.tags, *names])


def tags_for(path: str, rules: Mapping[str, FolderTags]) -> list[str]:
    """The tags for a new score, from every library folder it is in. One
    library folder can be inside another; the outer one's come first."""
    tags: list[str] = []
    for root in sorted(rules, key=len):
        tags = merge_tags(tags, tags_from_folder(path, root, rules[root]) or [])
    return tags


def missing_tags(scores: Iterable[Score], root: str, new: FolderTags,
                 old: FolderTags = FolderTags()) -> dict[int, list[str]]:
    """What to offer for the scores already in a folder, by score id.

    Only tags the change from `old` to `new` brings in. One the folder had
    before and a score does not was taken off that score on purpose.
    """
    plan = {}
    for score in scores:
        wanted = tags_from_folder(score.path, root, new)
        if not wanted:
            continue
        before = tags_from_folder(score.path, root, old) or []
        has = {tag.casefold() for tag in (*before, *score.tags)}
        lacking = [tag for tag in wanted if tag.casefold() not in has]
        if lacking:
            plan[score.id] = lacking
    return plan


def replace_folder(config, db, old: Path, new: Path) -> None:
    """Put a folder that was chosen again in place of the old one."""
    config.replace_directory(old, new)
    config.save()
    db.move_folder_tags(old, new)
