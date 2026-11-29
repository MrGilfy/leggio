# SPDX-License-Identifier: GPL-3.0-or-later
"""Tag editing rules shared by the metadata dialog and its widgets.

The editor deals with three lists: tags already on a score, tags typed into
the entry and tags offered as suggestions. Keeping the rules for splitting,
deduplicating and filtering those lists here makes them testable without GTK.
"""

from __future__ import annotations

from collections.abc import Iterable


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
