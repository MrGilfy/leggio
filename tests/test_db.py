# SPDX-License-Identifier: GPL-3.0-or-later
"""The SQLite library index."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from leggio.db import (
    SCHEMA,
    SCHEMA_VERSION,
    TAGS_EDITED,
    TAGS_SETTLED,
    Database,
)
from leggio.links import Link, make_link
from leggio.models import Annotation, Bookmark, CropRect


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "library.db")
    yield database
    database.close()


def scan(db, path, *, title="Title", composer=None, pages=4, key=None):
    return db.sync_from_scan(
        str(path), default_title=title, composer=composer, page_count=pages,
        file_size=1000, file_mtime=1.0, content_key=key,
    )


def ink(score_id, page, points=((0.1, 0.1), (0.2, 0.2))):
    return Annotation(
        id=0, score_id=score_id, page=page, kind=Annotation.INK,
        color="#ff0000", width=0.004, data={"points": [list(p) for p in points]},
        created=1.0,
    )


# ------------------------------------------------------------------ schema

def test_new_database_is_at_current_schema_version(tmp_path):
    path = tmp_path / "library.db"
    Database(path).close()
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_schema_2_library_gains_night_mode(tmp_path):
    path = tmp_path / "library.db"
    old_schema = SCHEMA.replace(
        ",\n  night_mode      INTEGER NOT NULL DEFAULT 0", ""
    )
    assert old_schema != SCHEMA
    with sqlite3.connect(path) as conn:
        conn.executescript(old_schema)
        conn.execute(
            "INSERT INTO scores (path, title, added, last_page) "
            "VALUES ('/a.pdf', 'A', 1.0, 3)"
        )
        conn.execute("PRAGMA user_version = 2")
    db = Database(path)
    [score] = db.all_scores()
    assert (score.last_page, score.night_mode) == (3, False)
    db.update_score(score.id, night_mode=True)
    assert db.get_score(score.id).night_mode is True
    db.close()
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_schema_3_library_gains_bookmarks(tmp_path):
    path = tmp_path / "library.db"
    old_schema = SCHEMA[:SCHEMA.index("-- Named places in a score")]
    assert "bookmarks" not in old_schema
    with sqlite3.connect(path) as conn:
        conn.executescript(old_schema)
        conn.execute(
            "INSERT INTO scores (path, title, added, last_page) "
            "VALUES ('/a.pdf', 'A', 1.0, 3)"
        )
        conn.execute("PRAGMA user_version = 3")
    db = Database(path)
    [score] = db.all_scores()
    db.add_bookmark(Bookmark(id=0, score_id=score.id, name="Trio", page=2))
    assert [b.name for b in db.bookmarks_for(score.id)] == ["Trio"]
    db.close()
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_library_from_0_4_4_is_migrated(tmp_path):
    """tests/data/library-0.4.4.sql was written by Leggio 0.4.4 itself."""
    path = tmp_path / "library.db"
    dump = Path(__file__).parent / "data" / "library-0.4.4.sql"
    with sqlite3.connect(path) as conn:
        conn.executescript(dump.read_text(encoding="utf-8"))
        tables = ("tags", "score_tags", "setlists", "setlist_items",
                  "annotations", "bookmarks")
        before = {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in tables}
        scores = conn.execute("SELECT * FROM scores").fetchall()
        assert all(before.values()) and len(scores) == 3

    for _ in range(2):          # and opening it again changes nothing more
        db = Database(path)
        aria, sonata, etude = db.all_scores()
        assert aria.tags == ("Piano", "Rock & Pop", "Übung")
        assert (sonata.tags, etude.tags) == (("Piano",), ())
        assert (aria.title, aria.title_locked) == ("Goldberg Aria", True)
        assert (aria.last_page, aria.last_offset, aria.night_mode) == (2, 0.5, True)
        assert aria.crop == CropRect(0.1, 0.1, 0.9, 0.9)
        [setlist] = db.all_setlists()
        assert [s.id for s in db.setlist_scores(setlist.id)] == [sonata.id, aria.id]
        assert [b.name for b in db.bookmarks_for(aria.id)] == ["Trio"]
        assert db.annotated_pages(aria.id) == {0, 1}
        assert len(db.links_for(sonata.id)) == 1
        assert db.folder_tags() == {}
        db.close()
        with sqlite3.connect(path) as conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
            assert before == {
                t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in tables
            }
            # The old columns as they were, and the tags known as the user's.
            now = conn.execute("SELECT * FROM scores").fetchall()
            assert [row[:-1] for row in now] == scores
            assert [row[-1] for row in now] == [
                TAGS_EDITED, TAGS_EDITED, TAGS_SETTLED,
            ]


def test_an_interrupted_migration_is_finished(tmp_path):
    path = tmp_path / "library.db"
    dump = Path(__file__).parent / "data" / "library-0.4.4.sql"
    with sqlite3.connect(path) as conn:
        conn.executescript(dump.read_text(encoding="utf-8"))
        conn.execute("ALTER TABLE scores ADD COLUMN "
                     "tags_state INTEGER NOT NULL DEFAULT 1")
    Database(path).close()
    with sqlite3.connect(path) as conn:
        states = conn.execute("SELECT tags_state FROM scores ORDER BY id").fetchall()
    assert states == [(TAGS_EDITED,), (TAGS_EDITED,), (TAGS_SETTLED,)]


def test_reopening_keeps_data(tmp_path):
    path = tmp_path / "library.db"
    first = Database(path)
    score_id, _ = scan(first, tmp_path / "a.pdf")
    first.close()
    second = Database(path)
    assert second.get_score(score_id).path == str(tmp_path / "a.pdf")
    second.close()


# ------------------------------------------------------------------ scores

def test_scan_inserts_then_updates(db, tmp_path):
    score_id, new = scan(db, tmp_path / "a.pdf", pages=4)
    assert new
    again, new = scan(db, tmp_path / "a.pdf", pages=7)
    assert (again, new) == (score_id, False)
    assert db.get_score(score_id).page_count == 7


def test_scan_never_overwrites_locked_title(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf", title="From file")
    db.update_score(score_id, title="Mine", title_locked=True)
    scan(db, tmp_path / "a.pdf", title="From file again")
    assert db.get_score(score_id).title == "Mine"


def test_scan_does_not_blank_a_known_composer(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf", composer="Bach")
    scan(db, tmp_path / "a.pdf", composer=None)
    assert db.get_score(score_id).composer == "Bach"


def test_moved_file_is_relinked_with_its_metadata(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "old.pdf", key="abc")
    db.update_score(score_id, last_page=5)
    moved = tmp_path / "new.pdf"        # old.pdf never existed on disk
    relinked, new = scan(db, moved, key="abc")
    assert (relinked, new) == (score_id, False)
    score = db.get_score(score_id)
    assert score.path == str(moved)
    assert score.last_page == 5


def test_copy_of_an_existing_file_gets_its_own_row(db, tmp_path):
    original = tmp_path / "a.pdf"
    original.write_bytes(b"%PDF")
    score_id, _ = scan(db, original, key="abc")
    copy_id, new = scan(db, tmp_path / "b.pdf", key="abc")
    assert new and copy_id != score_id


def test_mark_missing_except_flags_unseen_rows_once(db, tmp_path):
    seen, _ = scan(db, tmp_path / "a.pdf")
    gone, _ = scan(db, tmp_path / "b.pdf")
    assert db.mark_missing_except([seen]) == 1
    assert db.get_score(gone).missing
    assert not db.get_score(seen).missing
    assert db.mark_missing_except([seen]) == 0
    scan(db, tmp_path / "b.pdf")
    assert not db.get_score(gone).missing


def test_update_score_rejects_unknown_columns(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    with pytest.raises(ValueError):
        db.update_score(score_id, path="/etc/passwd")


def test_update_score_stores_bools_as_ints(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.update_score(score_id, missing=True)
    assert db.get_score(score_id).missing is True


def test_night_mode_is_per_score(db, tmp_path):
    a, _ = scan(db, tmp_path / "a.pdf")
    b, _ = scan(db, tmp_path / "b.pdf")
    db.update_score(a, night_mode=True)
    assert db.get_score(a).night_mode is True
    assert db.get_score(b).night_mode is False


def test_crop_round_trip_and_clear(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.set_crop(score_id, CropRect(0.1, 0.2, 0.9, 0.8), auto=False)
    score = db.get_score(score_id)
    assert score.crop == CropRect(0.1, 0.2, 0.9, 0.8)
    assert score.crop_auto is False
    db.set_crop(score_id, None, auto=True)
    assert db.get_score(score_id).crop is None


def test_forget_score_cascades(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    setlist = db.create_setlist("Gig")
    db.add_to_setlist(setlist, score_id)
    db.add_annotation(ink(score_id, 0))
    db.forget_score(score_id)
    assert db.get_score(score_id) is None
    assert db.setlist_scores(setlist) == []
    assert db.annotations_for(score_id, 0) == []


# -------------------------------------------------------------------- tags

def test_set_tags_strips_and_dedupes_case_insensitively(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.set_tags(score_id, [" Jazz ", "jazz", "", "Duet"])
    assert db.get_score(score_id).tags == ("Duet", "Jazz")


def tags_of(db, *score_ids):
    return [db.get_score(i).tags for i in score_ids]


def test_edit_tags_leaves_other_tags_alone(db, tmp_path):
    a, b, c = (scan(db, tmp_path / f"{n}.pdf")[0] for n in "abc")
    db.set_tags(a, ["Piano", "Bach"])
    db.set_tags(b, ["Piano", "Duet"])
    db.set_tags(c, ["Piano"])
    assert db.edit_tags([a, b], add=["Exam", "duet"], remove=["PIANO"]) == 2
    assert tags_of(db, a, b, c) == [
        ("Bach", "Duet", "Exam"), ("Duet", "Exam"), ("Piano",),
    ]


def test_edit_tags_counts_only_scores_that_change(db, tmp_path):
    a, b = (scan(db, tmp_path / f"{n}.pdf")[0] for n in "ab")
    db.set_tags(a, ["Piano"])
    assert db.edit_tags([a, b, b, 999], add=["piano"]) == 1
    assert db.edit_tags([a, b], add=["Piano"], remove=["Nothing"]) == 0
    assert db.edit_tags([], add=["Orphan"]) == 0
    assert db.all_tags() == [("Piano", 2)]


def test_edit_tags_matches_any_case_outside_ascii_too(db, tmp_path):
    a, b = (scan(db, tmp_path / f"{n}.pdf")[0] for n in "ab")
    db.set_tags(a, ["Übung"])
    db.edit_tags([a, b], add=["übung"])
    assert db.all_tags() == [("Übung", 2)]
    db.edit_tags([a, b], remove=["ÜBUNG"])
    assert db.all_tags() == []


def test_edit_tags_keeps_a_tag_both_added_and_removed(db, tmp_path):
    a, _ = scan(db, tmp_path / "a.pdf")
    db.set_tags(a, ["Piano"])
    db.edit_tags([a], add=["Piano"], remove=["piano"])
    assert tags_of(db, a) == [("Piano",)]


def test_edit_tags_is_all_or_nothing(db, tmp_path):
    ids = [scan(db, tmp_path / f"{n}.pdf")[0] for n in range(3)]
    db.edit_tags(ids, add=["Piano"])
    db._conn.execute(
        "CREATE TEMP TRIGGER fail BEFORE INSERT ON score_tags "
        f"WHEN NEW.score_id = {ids[-1]} BEGIN SELECT RAISE(ABORT, 'full'); END"
    )
    with pytest.raises(sqlite3.Error):
        db.edit_tags(ids, add=["Exam"], remove=["Piano"])
    assert tags_of(db, *ids) == [("Piano",)] * 3
    assert db.all_tags() == [("Piano", 3)]


def test_edit_tags_writes_500_scores_in_one_transaction(db, tmp_path):
    ids = [scan(db, tmp_path / f"{n}.pdf")[0] for n in range(500)]
    db.edit_tags(ids[::2], add=["Piano"])
    commits = []
    db._conn.set_trace_callback(
        lambda sql: commits.append(sql) if sql.startswith("COMMIT") else None
    )
    assert db.edit_tags(ids, add=["Exam", "Duet"], remove=["Piano"]) == 500
    db._conn.set_trace_callback(None)
    assert len(commits) == 1
    assert db.all_tags() == [("Duet", 500), ("Exam", 500)]


def test_unused_tags_are_dropped(db, tmp_path):
    a, _ = scan(db, tmp_path / "a.pdf")
    b, _ = scan(db, tmp_path / "b.pdf")
    db.set_tags(a, ["Jazz", "Duet"])
    db.set_tags(b, ["Jazz"])
    assert db.all_tags() == [("Duet", 1), ("Jazz", 2)]
    db.set_tags(a, [])
    assert db.all_tags() == [("Jazz", 1)]


# ---------------------------------------------------------------- setlists

def test_setlist_keeps_order(db, tmp_path):
    ids = [scan(db, tmp_path / f"{n}.pdf")[0] for n in "abc"]
    setlist = db.create_setlist("Gig")
    for score_id in ids:
        db.add_to_setlist(setlist, score_id)
    assert [s.id for s in db.setlist_scores(setlist)] == ids
    db.set_setlist_order(setlist, ids[::-1])
    assert [s.id for s in db.setlist_scores(setlist)] == ids[::-1]
    [listed] = db.all_setlists()
    assert (listed.name, listed.item_count) == ("Gig", 3)


def test_a_score_twice_in_a_setlist_is_one_object(db, tmp_path):
    # What the viewer changes on the first one, it finds on the second.
    a, b = (scan(db, tmp_path / f"{n}.pdf")[0] for n in "ab")
    setlist = db.create_setlist("Gig")
    for score_id in (a, b, a):
        db.add_to_setlist(setlist, score_id)
    first, other, again = db.setlist_scores(setlist)
    assert [first.id, other.id, again.id] == [a, b, a]
    assert first is again
    assert first is not other


def test_rename_and_delete_setlist(db):
    setlist = db.create_setlist("Gig")
    db.rename_setlist(setlist, "Concert")
    assert [s.name for s in db.all_setlists()] == ["Concert"]
    db.delete_setlist(setlist)
    assert db.all_setlists() == []


# ------------------------------------------------------------- annotations

def test_annotation_round_trip(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    annotation = ink(score_id, 2, points=((0.25, 0.5), (0.3, 0.55)))
    annotation.id = db.add_annotation(annotation)
    [stored] = db.annotations_for(score_id, 2)
    assert stored.id == annotation.id
    assert stored.points == [(0.25, 0.5), (0.3, 0.55)]
    assert db.annotated_pages(score_id) == {2}


def test_clear_annotations_returns_what_it_removed(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    for page in (0, 0, 1):
        db.add_annotation(ink(score_id, page))
    removed = db.clear_annotations(score_id, 0)
    assert len(removed) == 2
    assert db.annotations_for(score_id, 0) == []
    assert len(db.annotations_for(score_id, 1)) == 1


def test_clear_annotations_on_several_pages_restores_as_one(db, tmp_path):
    # A two-page spread or half-page view shows two pages; clearing the
    # screen removes both, and re-adding what was returned (which is what
    # undo does) brings both back.
    score_id, _ = scan(db, tmp_path / "a.pdf")
    for page in (2, 2, 3, 4):
        db.add_annotation(ink(score_id, page))
    removed = db.clear_annotations(score_id, 2, 3)
    assert sorted(a.page for a in removed) == [2, 2, 3]
    assert db.annotations_for(score_id, 2) == []
    assert db.annotations_for(score_id, 3) == []
    assert len(db.annotations_for(score_id, 4)) == 1

    for annotation in removed:
        db.add_annotation(annotation)
    assert len(db.annotations_for(score_id, 2)) == 2
    assert len(db.annotations_for(score_id, 3)) == 1


def test_clear_annotations_ignores_repeated_pages(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.add_annotation(ink(score_id, 1))
    assert len(db.clear_annotations(score_id, 1, 1)) == 1


def test_links_are_annotations(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    other_id, _ = scan(db, tmp_path / "b.pdf")
    db.add_annotation(ink(score_id, 3))
    first = db.add_annotation(make_link(score_id, 3, 0.8, 0.9, 1, 0.1, 0.2))
    second = db.add_annotation(make_link(score_id, 0, 0.5, 0.5, 4, 0.5, 0.1))
    db.add_annotation(make_link(other_id, 0, 0.5, 0.5, 1, 0.5, 0.5))

    rows = db.links_for(score_id)
    assert [r.id for r in rows] == [second, first]       # by source page
    assert Link.from_annotation(rows[1]).target_page == 1
    # A link lives on its source page, next to that page's ink.
    assert len(db.annotations_for(score_id, 3)) == 2


def test_clearing_a_page_removes_links_starting_there(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.add_annotation(make_link(score_id, 3, 0.8, 0.9, 1, 0.1, 0.2))
    removed = db.clear_annotations(score_id, 3)
    assert [r.kind for r in removed] == ["link"]
    assert db.links_for(score_id) == []
    for row in removed:                                  # what undo does
        db.add_annotation(row)
    assert len(db.links_for(score_id)) == 1


def test_forgetting_a_score_drops_its_links(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.add_annotation(make_link(score_id, 0, 0.5, 0.5, 2, 0.5, 0.5))
    db.forget_score(score_id)
    assert db.links_for(score_id) == []


# --------------------------------------------------------------- bookmarks

def mark(score_id, name, page, y=0.0):
    return Bookmark(id=0, score_id=score_id, name=name, page=page, x=0.5, y=y)


def test_bookmarks_come_in_score_order(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    other_id, _ = scan(db, tmp_path / "b.pdf")
    db.add_bookmark(mark(score_id, "Coda", 5))
    db.add_bookmark(mark(score_id, "Letter B", 2, y=0.6))
    db.add_bookmark(mark(score_id, "Trio", 2, y=0.1))
    db.add_bookmark(mark(other_id, "Elsewhere", 0))
    names = [b.name for b in db.bookmarks_for(score_id)]
    assert names == ["Trio", "Letter B", "Coda"]


def test_bookmark_names_are_trimmed_and_required(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    bookmark_id = db.add_bookmark(mark(score_id, "  2nd movement ", 1))
    assert db.bookmarks_for(score_id)[0].name == "2nd movement"
    with pytest.raises(ValueError):
        db.add_bookmark(mark(score_id, "   ", 1))
    with pytest.raises(ValueError):
        db.rename_bookmark(bookmark_id, "")


def test_rename_bookmark(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    bookmark_id = db.add_bookmark(mark(score_id, "Trio", 1))
    db.rename_bookmark(bookmark_id, "Trio (repeat)")
    assert db.bookmarks_for(score_id)[0].name == "Trio (repeat)"


def test_delete_bookmark_returns_it_for_undo(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    bookmark_id = db.add_bookmark(mark(score_id, "Trio", 3, y=0.42))
    removed = db.delete_bookmark(bookmark_id)
    assert db.bookmarks_for(score_id) == []
    assert db.delete_bookmark(bookmark_id) is None
    db.add_bookmark(removed)                     # what Undo does
    [restored] = db.bookmarks_for(score_id)
    assert (restored.name, restored.page, restored.y) == ("Trio", 3, 0.42)


def test_bookmarks_survive_clearing_a_page(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.add_bookmark(mark(score_id, "Trio", 1))
    db.add_annotation(ink(score_id, 1))
    db.clear_annotations(score_id, 1)
    assert [b.name for b in db.bookmarks_for(score_id)] == ["Trio"]


def test_forgetting_a_score_drops_its_bookmarks(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    db.add_bookmark(mark(score_id, "Trio", 1))
    db.forget_score(score_id)
    assert db.bookmarks_for(score_id) == []


def test_delete_annotations(db, tmp_path):
    score_id, _ = scan(db, tmp_path / "a.pdf")
    keep = db.add_annotation(ink(score_id, 0))
    drop = db.add_annotation(ink(score_id, 0))
    db.delete_annotations([drop])
    db.delete_annotations([])
    assert [a.id for a in db.annotations_for(score_id, 0)] == [keep]
