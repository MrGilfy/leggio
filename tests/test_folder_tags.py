# SPDX-License-Identifier: GPL-3.0-or-later
"""Tags from library folders: which ones, and when a scan gives them."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

cairo = pytest.importorskip("cairo")
pytest.importorskip("gi")

from leggio import sandbox  # noqa: E402
from leggio.config import Config  # noqa: E402
from leggio.db import Database  # noqa: E402
from leggio.folder_tags import (  # noqa: E402
    FolderTags,
    missing_tags,
    replace_folder,
    suggested_tags,
    tag_from_name,
    tags_for,
)
from leggio.models import Score  # noqa: E402
from leggio.scanner import Scanner, index_file  # noqa: E402

# ------------------------------------------------------------------ the rules


def test_a_folder_name_with_commas_is_one_tag():
    assert tag_from_name(" Bach, J.  S. ") == "Bach J. S."
    assert tag_from_name(",") == ""


def test_the_readable_folder_name_is_suggested(monkeypatch):
    assert suggested_tags(Path("/home/me/Piano")) == ["Piano"]
    portal = Path("/run/user/1000/doc/1a2b3c4d")
    # The portal may only tell its own ID, which is no name for a tag.
    assert suggested_tags(portal) == []
    assert suggested_tags(portal / "Piano") == ["Piano"]
    monkeypatch.setattr(sandbox, "host_path", lambda _p: "/home/me/Violin, solo")
    assert suggested_tags(portal) == ["Violin solo"]


def test_folder_tags_come_before_subfolder_names():
    rules = {"/m": FolderTags(("Piano",), subfolders=True)}
    assert tags_for("/m/Bach/Suites/a.pdf", rules) == ["Piano", "Bach", "Suites"]
    assert tags_for("/m/piano/a.pdf", rules) == ["Piano"]
    assert tags_for("/m/a.pdf", rules) == ["Piano"]
    assert tags_for("/music/Bach/a.pdf", rules) == []


def test_subfolder_names_are_off_by_default():
    assert not FolderTags().subfolders
    assert tags_for("/m/Bach/a.pdf", {"/m": FolderTags(("Piano",))}) == ["Piano"]


def test_a_library_folder_inside_another_adds_to_it():
    rules = {"/m/Bach": FolderTags(("Baroque",)), "/m": FolderTags((), True)}
    assert tags_for("/m/Bach/a.pdf", rules) == ["Bach", "Baroque"]


def score(score_id, path, *tags):
    return Score(id=score_id, path=path, title="", tags=tags)


def test_existing_scores_are_offered_only_what_they_lack():
    scores = [score(1, "/m/a.pdf"), score(2, "/m/b.pdf", "PIANO"),
              score(3, "/other/c.pdf"), score(4, "/m/Bach/d.pdf", "Piano")]
    assert missing_tags(scores, "/m", FolderTags(("Piano",), True)) == {
        1: ["Piano"], 4: ["Bach"],
    }


def test_changing_folder_tags_does_not_offer_a_removed_tag_again():
    # "Piano" was given and then taken off score 1; now "Exam" is added.
    scores = [score(1, "/m/a.pdf"), score(2, "/m/b.pdf", "Piano")]
    old, new = FolderTags(("Piano",)), FolderTags(("Piano", "Exam"))
    assert missing_tags(scores, "/m", new, old) == {1: ["Exam"], 2: ["Exam"]}
    assert missing_tags(scores, "/m", old, new) == {}


# ------------------------------------------------------------------- scanning

def make_pdf(path: Path, label: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    surface = cairo.PDFSurface(str(path), 200, 300)
    ctx = cairo.Context(surface)
    ctx.move_to(20, 40)
    ctx.show_text(label)
    ctx.show_page()
    surface.finish()
    return path


@pytest.fixture
def db(tmp_path):
    database = Database(tmp_path / "library.db")
    yield database
    database.close()


@pytest.fixture
def piano(tmp_path, db):
    root = tmp_path / "Piano"
    make_pdf(root / "Bach" / "Aria.pdf", "Aria")
    make_pdf(root / "Sonata.pdf", "Sonata")
    db.set_folder_tags(root, FolderTags(("Piano",), subfolders=True))
    return root


def scan(db, *roots):
    return Scanner(db).scan(list(roots))


def tags(db):
    return {Path(s.path).name: s.tags for s in db.all_scores()}


def ids(db):
    return {Path(s.path).name: s.id for s in db.all_scores()}


def test_new_scores_get_the_tags_of_their_folder(db, piano):
    scan(db, piano)
    assert tags(db) == {"Aria.pdf": ("Bach", "Piano"), "Sonata.pdf": ("Piano",)}
    make_pdf(piano / "Chopin" / "Etude.pdf", "Etude")
    scan(db, piano)
    assert tags(db)["Etude.pdf"] == ("Chopin", "Piano")


def test_a_removed_tag_is_not_added_back(db, piano):
    scan(db, piano)
    aria, sonata = ids(db)["Aria.pdf"], ids(db)["Sonata.pdf"]
    db.set_tags(aria, ["Bach"])
    db.edit_tags([sonata], remove=["Piano"])
    scan(db, piano)
    make_pdf(piano / "Sonata.pdf", "Sonata, second edition")    # read again
    scan(db, piano)
    assert tags(db) == {"Aria.pdf": ("Bach",), "Sonata.pdf": ()}


def test_changed_folder_tags_leave_known_scores_alone(db, piano):
    scan(db, piano)
    db.set_folder_tags(piano, FolderTags(("Keyboard",)))
    scan(db, piano)
    assert tags(db) == {"Aria.pdf": ("Bach", "Piano"), "Sonata.pdf": ("Piano",)}


def test_moved_and_renamed_scores_keep_their_own_tags(db, piano, tmp_path):
    violin = tmp_path / "Violin"
    violin.mkdir()
    db.set_folder_tags(violin, FolderTags(("Violin",)))
    scan(db, piano, violin)
    db.set_tags(ids(db)["Sonata.pdf"], [])
    before = ids(db)
    (piano / "Bach" / "Aria.pdf").rename(violin / "Air.pdf")
    (piano / "Sonata.pdf").rename(piano / "Bach" / "Moonlight.pdf")
    assert scan(db, piano, violin).added == 0
    assert tags(db) == {"Air.pdf": ("Bach", "Piano"), "Moonlight.pdf": ()}
    assert ids(db)["Air.pdf"] == before["Aria.pdf"]


@pytest.mark.parametrize("own", [["Exam"], []])
def test_a_score_moved_by_copy_and_delete_keeps_its_own_tags(
    db, piano, tmp_path, own
):
    violin = tmp_path / "Violin"
    violin.mkdir()
    db.set_folder_tags(violin, FolderTags(("Violin",)))
    scan(db, piano, violin)
    db.set_tags(ids(db)["Sonata.pdf"], own)
    shutil.copy(piano / "Sonata.pdf", violin / "Copy.pdf")
    scan(db, piano, violin)
    assert tags(db)["Copy.pdf"] == ("Violin",)      # a score of its own so far
    (piano / "Sonata.pdf").unlink()
    assert scan(db, piano, violin).merged == 1
    assert tags(db)["Copy.pdf"] == tuple(own)


def test_tags_changed_on_the_copy_win_when_the_original_goes(db, piano, tmp_path):
    violin = tmp_path / "Violin"
    violin.mkdir()
    db.set_folder_tags(violin, FolderTags(("Violin",)))
    scan(db, piano, violin)
    shutil.copy(piano / "Sonata.pdf", violin / "Copy.pdf")
    scan(db, piano, violin)
    db.set_tags(ids(db)["Copy.pdf"], [])
    (piano / "Sonata.pdf").unlink()
    assert scan(db, piano, violin).merged == 1
    assert tags(db)["Copy.pdf"] == ()


def test_a_folder_chosen_again_keeps_its_tags_and_its_scores_theirs(
    db, piano, tmp_path
):
    config = Config({"library": {}}, tmp_path / "config.toml")
    config.directories = [piano]
    scan(db, piano)
    db.set_tags(ids(db)["Aria.pdf"], ["Mine"])
    moved = tmp_path / "Klavier"
    piano.rename(moved)
    replace_folder(config, db, piano, moved)
    make_pdf(moved / "Etude.pdf", "Etude")
    scan(db, *config.directories)
    assert config.directories == [moved]
    assert db.folder_tags() == {str(moved): FolderTags(("Piano",), True)}
    assert tags(db) == {
        "Aria.pdf": ("Mine",), "Sonata.pdf": ("Piano",), "Etude.pdf": ("Piano",),
    }


def test_a_pdf_opened_in_a_library_folder_before_the_scan_gets_its_tags(db, piano):
    index_file(db, piano / "Sonata.pdf", [piano])
    assert tags(db) == {"Sonata.pdf": ("Piano",)}


def test_a_pdf_first_opened_through_the_portal_gets_its_tags_once(
    db, piano, tmp_path
):
    # The same file under a path of its own, as the file manager hands it out.
    portal = tmp_path / "doc" / "1a2b" / "Sonata.pdf"
    portal.parent.mkdir(parents=True)
    portal.symlink_to(piano / "Sonata.pdf")
    index_file(db, portal, [piano])
    assert tags(db) == {"Sonata.pdf": ()}
    scan(db, piano)
    assert tags(db)["Sonata.pdf"] == ("Piano",)
    db.set_tags(ids(db)["Sonata.pdf"], [])
    (piano / "Sonata.pdf").rename(piano / "Bach" / "Sonata.pdf")
    scan(db, piano)
    assert tags(db)["Sonata.pdf"] == ()


def test_tags_given_before_the_first_scan_are_not_replaced(db, piano, tmp_path):
    outside = make_pdf(tmp_path / "Downloads" / "Etude.pdf", "Etude")
    index_file(db, outside, [piano])
    db.set_tags(ids(db)["Etude.pdf"], ["Mine"])
    outside.rename(piano / "Etude.pdf")
    scan(db, piano)
    assert tags(db)["Etude.pdf"] == ("Mine",)


def test_a_known_score_whose_folder_joins_the_library_is_left_to_ask(
    db, piano, tmp_path
):
    index_file(db, piano / "Sonata.pdf")        # not a library folder yet
    scan(db, piano)
    assert tags(db)["Sonata.pdf"] == ()
    assert missing_tags(
        db.all_scores(), str(piano), db.folder_tags()[str(piano)]
    ) == {ids(db)["Sonata.pdf"]: ["Piano"]}
    # Said no; moving the file must not bring them in after all.
    (piano / "Sonata.pdf").rename(piano / "Bach" / "Sonata.pdf")
    scan(db, piano)
    assert tags(db)["Sonata.pdf"] == ()


def test_scanning_never_changes_a_pdf(db, piano):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in piano.rglob("*.pdf")}
    scan(db, piano)
    db.edit_tags(ids(db).values(), add=["Exam"])
    scan(db, piano)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in before} == before


# --------------------------------------------------------------- the database

def test_folder_tags_round_trip(db):
    rule = FolderTags(("Übung", "Rock & Pop"), subfolders=True)
    db.set_folder_tags(Path("/m"), rule)
    assert db.folder_tags() == {"/m": rule}
    db.set_folder_tags(Path("/m"), FolderTags())
    assert db.folder_tags() == {}


def test_a_folder_keeps_its_own_tags_when_another_is_replaced_by_it(db):
    db.set_folder_tags(Path("/old"), FolderTags(("Old",)))
    db.set_folder_tags(Path("/new"), FolderTags(("New",)))
    db.move_folder_tags(Path("/old"), Path("/new"))
    assert db.folder_tags() == {"/new": FolderTags(("New",))}


def test_add_tags_gives_each_score_its_own(db, piano):
    scan(db, piano)
    known = ids(db)
    plan = {known["Aria.pdf"]: ["Suite", "piano"], known["Sonata.pdf"]: ["Exam"],
            999: ["Ghost"]}
    assert db.add_tags(plan) == 2
    assert tags(db) == {
        "Aria.pdf": ("Bach", "Piano", "Suite"), "Sonata.pdf": ("Exam", "Piano"),
    }
    assert db.add_tags({}) == 0
