# SPDX-License-Identifier: GPL-3.0-or-later
"""Tag editor rules: comma-separated entry text and suggestion filtering."""

from leggio.tags import (
    BulkTags,
    fit_tags,
    merge_tags,
    names_by_use,
    parse_tags,
    suggest_tags,
    wrap_tags,
)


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


def test_names_by_use_puts_the_most_used_first():
    assert names_by_use([("A", 1), ("B", 5), ("C", 1)]) == ["B", "A", "C"]


# ------------------------------------------------------- several scores at once

def bulk():
    return BulkTags([("Piano", "Bach"), ("piano", "Duet"), ("PIANO", "Bach")])


def shown(tags):
    return [(t.name, t.count, t.on_all) for t in tags.tags]


def test_bulk_tells_tags_on_all_scores_from_tags_on_some():
    assert shown(bulk()) == [
        ("Piano", 3, True), ("Bach", 2, False), ("Duet", 1, False),
    ]


def test_bulk_without_edits_changes_nothing():
    assert bulk().changes() == ([], [])


def test_bulk_add_and_remove_name_only_what_was_touched():
    tags = bulk()
    tags.add(["Exam"])
    tags.add(["bach"])          # on some: now on all, under its known name
    tags.remove("Piano")
    assert tags.changes() == (["Bach", "Exam"], ["Piano"])


def test_bulk_adding_a_tag_every_score_has_is_no_change():
    tags = bulk()
    tags.add(["PIANO", " "])
    assert tags.changes() == ([], [])


def test_bulk_a_removed_tag_is_gone_from_the_list():
    tags = bulk()
    tags.remove("Piano")
    tags.remove("bach")
    assert tags.names == ["Duet"]
    assert tags.changes() == ([], ["Bach", "Piano"])


def test_bulk_a_tag_added_to_all_can_still_be_removed():
    tags = bulk()
    tags.add(["Bach"])
    assert ("Bach", 2, True) in shown(tags)
    tags.remove("Bach")
    assert tags.changes() == ([], ["Bach"])


def test_bulk_taking_back_a_new_tag_forgets_it():
    tags = bulk()
    tags.add(["Exam"])
    tags.remove("exam")
    assert "Exam" not in tags.names and tags.changes() == ([], [])


def test_bulk_adding_undoes_a_removal():
    tags = bulk()
    tags.remove("Piano")
    tags.add(["piano"])
    tags.remove("Bach")
    tags.add(["Bach"])
    assert tags.changes() == (["Bach"], [])


def test_bulk_counts_text_not_added_yet_without_changing_the_chips():
    tags = bulk()
    tags.remove("Duet")
    assert tags.changes("Exam, duet, piano") == (["Duet", "Exam"], [])
    assert tags.changes() == ([], ["Duet"])


def test_bulk_does_not_count_a_repeated_tag_twice():
    assert shown(BulkTags([("Bach", "BACH"), ()])) == [("Bach", 1, False)]


def test_all_tags_of_a_card_show_if_they_fit():
    assert fit_tags([40, 30, 30], 110, 5, 25) == [0, 1, 2]
    assert fit_tags([], 110, 5, 25) == []


def test_tags_that_do_not_fit_leave_room_for_their_number():
    # Two would fit alone, but not with the "+1" behind them.
    assert fit_tags([40, 40, 40], 109, 5, 25) == [0]
    assert fit_tags([40, 40, 40], 115, 5, 25) == [0, 1]


def test_a_tag_too_long_for_a_card_does_not_hide_the_others():
    assert fit_tags([500, 40], 100, 5, 25) == [1]
    assert fit_tags([500], 100, 5, 25) == []


def test_tags_wrap_like_words_and_a_long_one_has_its_own_line():
    assert wrap_tags([40, 40, 40], 100, 5) == [[0, 1], [2]]
    assert wrap_tags([40, 500, 40, 55], 100, 5) == [[0], [1], [2, 3]]
    assert wrap_tags([], 100, 5) == []
