# SPDX-License-Identifier: GPL-3.0-or-later
"""Tag editor rules: comma-separated entry text and suggestion filtering."""

from leggio.tags import merge_tags, parse_tags, suggest_tags


def test_parse_tags_splits_trims_and_deduplicates_ignoring_case():
    assert parse_tags(" Piano, violin ,PIANO, , ") == ["Piano", "violin"]


def test_merge_tags_skips_blank_and_case_insensitive_duplicates():
    assert merge_tags(["Piano"], ["piano", " Violin ", "", "cello"]) == [
        "Piano",
        "Violin",
        "cello",
    ]


def test_uncommitted_entry_text_is_included_without_duplicates():
    assert merge_tags(["Piano"], parse_tags(" violin, PIANO ")) == [
        "Piano",
        "violin",
    ]


def test_suggestions_without_query_are_the_most_used_unselected_tags():
    all_tags = ["Piano", "Violin", "Cello", "Flute"]
    assert suggest_tags(all_tags, ["VIOLIN"], limit=2) == ["Piano", "Cello"]


def test_suggestions_with_a_query_only_match_and_ignore_case():
    all_tags = ["Piano", "Fortepiano", "Violin"]
    assert suggest_tags(all_tags, ["Piano"], " iano ") == ["Fortepiano"]


def test_suggestions_with_no_match_are_empty():
    assert suggest_tags(["Piano", "Violin"], [], "trumpet") == []


def test_selected_tags_are_excluded_ignoring_case():
    assert suggest_tags(["Piano", "Fortepiano"], ["piano"], "piano") == [
        "Fortepiano"
    ]
