# SPDX-License-Identifier: GPL-3.0-or-later
"""SQLite library index.

One connection shared across threads behind a lock, in WAL mode.

The scanner never deletes rows or overwrites user metadata: a file that
disappears is only flagged `missing`. The one exception is a missing score
that duplicates a live one, which is merged into it.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Iterable, Mapping, Optional, Sequence

from .folder_tags import FolderTags, tags_for
from .models import Annotation, Bookmark, CropRect, Score, Setlist
from .tags import merge_tags

log = logging.getLogger(__name__)

SCHEMA_VERSION = 5

# scores.tags_state: whether the tags of library folders are still due, and
# whose tags they are. Folder tags are given once, never by a later scan.
TAGS_DUE = 0        # opened from outside; not in a library folder yet
TAGS_SETTLED = 1    # as the folders gave them, or none
TAGS_EDITED = 2     # changed by the user

SCHEMA = """
CREATE TABLE IF NOT EXISTS scores (
  id              INTEGER PRIMARY KEY,
  path            TEXT    NOT NULL UNIQUE,
  title           TEXT    NOT NULL,
  composer        TEXT,
  page_count      INTEGER NOT NULL DEFAULT 0,
  file_size       INTEGER,
  file_mtime      REAL,
  content_key     TEXT,
  added           REAL    NOT NULL,
  last_opened     REAL,
  last_page       INTEGER NOT NULL DEFAULT 0,
  last_offset     REAL    NOT NULL DEFAULT 0.0,
  rotation        INTEGER NOT NULL DEFAULT 0,
  crop_x0         REAL,
  crop_y0         REAL,
  crop_x1         REAL,
  crop_y1         REAL,
  crop_auto       INTEGER NOT NULL DEFAULT 1,
  fit_mode        TEXT,
  spread_override TEXT,
  missing         INTEGER NOT NULL DEFAULT 0,
  title_locked    INTEGER NOT NULL DEFAULT 0,
  composer_locked INTEGER NOT NULL DEFAULT 0,
  night_mode      INTEGER NOT NULL DEFAULT 0,
  tags_state      INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_scores_title       ON scores(title);
CREATE INDEX IF NOT EXISTS idx_scores_composer    ON scores(composer);
CREATE INDEX IF NOT EXISTS idx_scores_content_key ON scores(content_key);

CREATE TABLE IF NOT EXISTS tags (
  id   INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);

CREATE TABLE IF NOT EXISTS score_tags (
  score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
  tag_id   INTEGER NOT NULL REFERENCES tags(id)   ON DELETE CASCADE,
  PRIMARY KEY (score_id, tag_id)
);

CREATE TABLE IF NOT EXISTS setlists (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  created     REAL NOT NULL,
  last_opened REAL
);

CREATE TABLE IF NOT EXISTS setlist_items (
  id         INTEGER PRIMARY KEY,
  setlist_id INTEGER NOT NULL REFERENCES setlists(id) ON DELETE CASCADE,
  score_id   INTEGER NOT NULL REFERENCES scores(id)   ON DELETE CASCADE,
  position   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_setlist_items ON setlist_items(setlist_id, position);

-- Annotations are vectors in page coordinates (fractions of the uncropped,
-- unrotated page), never pixels. That is the only representation that stays
-- glued to the notation when the crop, rotation, zoom or window size change.
CREATE TABLE IF NOT EXISTS annotations (
  id       INTEGER PRIMARY KEY,
  score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
  page     INTEGER NOT NULL,
  kind     TEXT    NOT NULL,   -- 'ink' | 'symbol' | 'link'
  color    TEXT    NOT NULL,   -- #rrggbb or #rrggbbaa
  width    REAL    NOT NULL,   -- stroke width as a fraction of page width
  data     TEXT    NOT NULL,   -- JSON payload, see models.Annotation
  created  REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_annotations ON annotations(score_id, page);

-- Named places in a score (schema 4). Not annotations: they are not drawn
-- on the page, and clearing a page's ink must not remove them. (x, y) is
-- in page space, the point at the top of the screen when it was added.
CREATE TABLE IF NOT EXISTS bookmarks (
  id       INTEGER PRIMARY KEY,
  score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
  name     TEXT    NOT NULL,
  page     INTEGER NOT NULL,
  x        REAL    NOT NULL,
  y        REAL    NOT NULL,
  created  REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_bookmarks ON bookmarks(score_id, page);

-- Tags for the new scores of a library folder (schema 5). By name, not by
-- tags.id: a tag no score uses yet is not in that table.
CREATE TABLE IF NOT EXISTS folder_tags (
  path       TEXT    PRIMARY KEY,
  tags       TEXT    NOT NULL,             -- JSON list of names
  subfolders INTEGER NOT NULL DEFAULT 0    -- subfolder names are tags too
);
"""

# The only columns update_score() may set by name; keeps its dynamic SQL safe.
WRITABLE = frozenset({
    "title", "composer", "last_opened", "last_page", "last_offset",
    "rotation", "crop_x0", "crop_y0", "crop_x1", "crop_y1", "crop_auto",
    "fit_mode", "spread_override", "missing", "title_locked",
    "composer_locked", "page_count", "night_mode",
})

# Columns added after the first release: (name, definition).
ADDED_COLUMNS = (
    ("night_mode", "INTEGER NOT NULL DEFAULT 0"),   # schema 3
    ("tags_state", "INTEGER NOT NULL DEFAULT 1"),   # schema 5
)


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.execute("PRAGMA synchronous = NORMAL")
            self._migrate()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _migrate(self) -> None:
        conn = self._conn
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        conn.executescript(SCHEMA)
        # CREATE TABLE IF NOT EXISTS leaves an older scores table as it was.
        present = {r["name"] for r in conn.execute("PRAGMA table_info(scores)")}
        for name, definition in ADDED_COLUMNS:
            if name not in present:
                conn.execute(f"ALTER TABLE scores ADD COLUMN {name} {definition}")
        if version < 5:
            # Up to here only the user could have put tags on a score.
            conn.execute(
                "UPDATE scores SET tags_state = ? "
                "WHERE id IN (SELECT score_id FROM score_tags)", (TAGS_EDITED,)
            )
        if version < SCHEMA_VERSION:
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        conn.commit()

    # ---------------------------------------------------------------- scores

    def _tags_map(self) -> dict[int, tuple[str, ...]]:
        rows = self._conn.execute(
            "SELECT st.score_id, t.name FROM score_tags st "
            "JOIN tags t ON t.id = st.tag_id ORDER BY t.name"
        ).fetchall()
        out: dict[int, list[str]] = {}
        for row in rows:
            out.setdefault(row["score_id"], []).append(row["name"])
        return {k: tuple(v) for k, v in out.items()}

    def all_scores(self) -> list[Score]:
        with self._lock:
            tags = self._tags_map()
            rows = self._conn.execute("SELECT * FROM scores").fetchall()
            return [Score.from_row(r, tags.get(r["id"], ())) for r in rows]

    def get_score(self, score_id: int) -> Optional[Score]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM scores WHERE id = ?", (score_id,)
            ).fetchone()
            if row is None:
                return None
            return Score.from_row(row, self._tags_map().get(score_id, ()))

    def update_score(self, score_id: int, **fields) -> None:
        unknown = set(fields) - WRITABLE
        if unknown:
            raise ValueError(f"not writable: {sorted(unknown)}")
        if not fields:
            return
        assignments = ", ".join(f"{name} = ?" for name in fields)
        values = [
            int(v) if isinstance(v, bool) else v for v in fields.values()
        ]
        with self._lock:
            self._conn.execute(
                f"UPDATE scores SET {assignments} WHERE id = ?",
                (*values, score_id),
            )
            self._conn.commit()

    def set_crop(self, score_id: int, crop: Optional[CropRect], auto: bool) -> None:
        if crop is None:
            self.update_score(
                score_id, crop_x0=None, crop_y0=None, crop_x1=None,
                crop_y1=None, crop_auto=auto,
            )
        else:
            self.update_score(
                score_id, crop_x0=crop.x0, crop_y0=crop.y0, crop_x1=crop.x1,
                crop_y1=crop.y1, crop_auto=auto,
            )

    def sync_from_scan(
        self,
        path: str,
        *,
        default_title: str,
        composer: Optional[str],
        page_count: int,
        file_size: int,
        file_mtime: float,
        content_key: Optional[str],
        library_roots: Optional[Iterable[Path]] = None,
        in_library: bool = True,
    ) -> tuple[int, bool]:
        """Insert, update or relink one scanned file.

        Returns (score_id, is_new). User-edited fields are never clobbered:
        title and composer are only refreshed while their *_locked flag is 0.

        `library_roots` are the folders a library scan covers. A score
        with the same content whose path is in none of them is relinked
        even though its old path still opens; see _relinkable().

        A score gets the tags of its library folders here, when it first
        appears in one: `in_library` says that this path is in one. After
        that its tags are its own, wherever the file goes.
        """
        roots = None
        if library_roots is not None:
            roots = [str(root).rstrip("/") + "/" for root in library_roots]
        with self._lock:
            conn = self._conn
            row = conn.execute(
                "SELECT * FROM scores WHERE path = ?", (path,)
            ).fetchone()

            relinked = False
            if row is None and content_key:
                # A moved file keeps its row: relink one with the same
                # fingerprint whose old path is gone, or no longer in the
                # library. Checked on disk, as `missing` is only set
                # after the whole scan.
                candidates = conn.execute(
                    "SELECT * FROM scores WHERE content_key = ? "
                    "ORDER BY missing DESC, last_opened DESC",
                    (content_key,),
                ).fetchall()
                for candidate in candidates:
                    if self._relinkable(candidate["path"], roots):
                        row = candidate
                        relinked = True
                        log.info("relinking %r -> %r", row["path"], path)
                        conn.execute(
                            "UPDATE scores SET path = ? WHERE id = ?",
                            (path, row["id"]),
                        )
                        break

            if row is None:
                cursor = conn.execute(
                    "INSERT INTO scores (path, title, composer, page_count, "
                    "file_size, file_mtime, content_key, added, missing, "
                    "tags_state) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
                    (path, default_title, composer, page_count, file_size,
                     file_mtime, content_key, time.time(), TAGS_DUE),
                )
                score_id = int(cursor.lastrowid)
                if in_library:
                    self._settle_tags(score_id, path)
                conn.commit()
                return score_id, True

            if relinked and in_library and row["tags_state"] == TAGS_DUE:
                # Opened from outside before, so new to the library. Inside
                # a Flatpak that is any PDF opened from the file manager.
                self._settle_tags(row["id"], path)

            updates = {
                "page_count": page_count,
                "file_size": file_size,
                "file_mtime": file_mtime,
                "content_key": content_key,
                "missing": 0,
            }
            if not row["title_locked"]:
                updates["title"] = default_title
            if not row["composer_locked"] and composer:
                updates["composer"] = composer
            assignments = ", ".join(f"{k} = ?" for k in updates)
            conn.execute(
                f"UPDATE scores SET {assignments} WHERE id = ?",
                (*updates.values(), row["id"]),
            )
            conn.commit()
            return int(row["id"]), False

    def _settle_tags(self, score_id: int, path: str) -> None:
        """Give a score that is new to the library its folders' tags."""
        self._conn.executemany(
            "INSERT OR IGNORE INTO score_tags (score_id, tag_id) VALUES (?, ?)",
            [(score_id, tag_id)
             for tag_id in self._tag_ids(tags_for(path, self.folder_tags()))],
        )
        self._conn.execute(
            "UPDATE scores SET tags_state = ? WHERE id = ?",
            (TAGS_SETTLED, score_id),
        )

    def settle_known(self) -> None:
        """After a scan: a score that was known before its folder joined the
        library is not new there. The user is asked about those instead."""
        with self._lock, self._conn as conn:
            conn.execute(
                "UPDATE scores SET tags_state = ? "
                "WHERE tags_state = ? AND missing = 0", (TAGS_SETTLED, TAGS_DUE)
            )

    @staticmethod
    def _relinkable(old_path: str, roots: Optional[list[str]]) -> bool:
        """Whether a score may move to a new path with the same content.

        Yes when its file is gone. Also yes, during a library scan, when
        its path lies outside every library folder: the scan is about to
        flag it missing anyway. That is the case inside a Flatpak after a
        folder was removed and one of its subfolders added. Each folder
        picked gets a document portal path of its own, and the removed
        folder's path keeps working, so the file looks like a second copy
        when it is the same one. Two copies that are both inside library
        folders stay two scores.
        """
        if not Path(old_path).exists():
            return True
        return roots is not None and not any(
            old_path.startswith(root) for root in roots
        )

    def mark_missing_except(self, seen_ids: Iterable[int]) -> int:
        """Flag every score not seen by this scan. Rows are kept forever;
        the user's metadata outlives the file."""
        seen = list(seen_ids)
        with self._lock:
            if seen:
                placeholders = ",".join("?" * len(seen))
                cursor = self._conn.execute(
                    f"UPDATE scores SET missing = 1 "
                    f"WHERE missing = 0 AND id NOT IN ({placeholders})",
                    seen,
                )
            else:
                cursor = self._conn.execute(
                    "UPDATE scores SET missing = 1 WHERE missing = 0"
                )
            self._conn.commit()
            return cursor.rowcount

    def forget_score(self, score_id: int) -> None:
        """Explicit user action only - removes a row and its links."""
        with self._lock:
            self._conn.execute("DELETE FROM scores WHERE id = ?", (score_id,))
            self._conn.commit()

    def gone_scores(self) -> list[int]:
        """Ids of the missing scores whose file is really gone.

        A score can be flagged missing while its file still opens: a PDF
        opened from outside the library folders, or one in a folder that
        was taken out of the library. Those are not in this list.
        """
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, path FROM scores WHERE missing = 1"
            ).fetchall()
        return [r["id"] for r in rows if not Path(r["path"]).exists()]

    def forget_missing(self) -> int:
        """Explicit user action only - removes every missing score whose
        file is gone (see gone_scores), with its annotations, bookmarks
        and setlist entries. Returns how many were removed."""
        ids = self.gone_scores()
        with self._lock:
            self._conn.executemany(
                "DELETE FROM scores WHERE id = ? AND missing = 1",
                [(score_id,) for score_id in ids],
            )
            self._conn.commit()
        return len(ids)

    def merge_missing_duplicates(self) -> int:
        """Fold each missing score into a live one with the same content.

        Before 0.4.4, removing a library folder and adding its subfolders
        left every file in the library twice: a new score, and the old one
        flagged missing with the annotations on it. Each such pair becomes
        one score again, under the live score's id and path. Returns how
        many missing scores were merged away.
        """
        with self._lock:
            conn = self._conn
            pairs = conn.execute(
                "SELECT m.id AS old, ("
                "  SELECT l.id FROM scores l "
                "  WHERE l.missing = 0 AND l.content_key = m.content_key "
                "  ORDER BY l.last_opened IS NULL, l.last_opened DESC, l.id "
                "  LIMIT 1) AS new "
                "FROM scores m "
                "WHERE m.missing = 1 AND m.content_key IS NOT NULL ORDER BY m.id"
            ).fetchall()
            merged = 0
            for pair in pairs:
                if pair["new"] is not None:
                    self._merge_score(pair["old"], pair["new"])
                    merged += 1
            conn.commit()
            return merged

    def _merge_score(self, old_id: int, new_id: int) -> None:
        """Move everything the user made on one score to another, then
        delete the first. What the target already has of its own wins;
        drawings and jump links are kept from both."""
        conn = self._conn
        old = conn.execute("SELECT * FROM scores WHERE id = ?", (old_id,)).fetchone()
        new = conn.execute("SELECT * FROM scores WHERE id = ?", (new_id,)).fetchone()

        updates: dict[str, object] = {}
        if new["last_opened"] is None and old["last_opened"] is not None:
            for name in ("last_opened", "last_page", "last_offset"):
                updates[name] = old[name]
        if old["night_mode"] and not new["night_mode"]:
            updates["night_mode"] = 1
        if old["rotation"] and not new["rotation"]:
            updates["rotation"] = old["rotation"]
        if new["crop_x0"] is None and old["crop_x0"] is not None:
            for name in ("crop_x0", "crop_y0", "crop_x1", "crop_y1", "crop_auto"):
                updates[name] = old[name]
        for name in ("fit_mode", "spread_override"):
            if new[name] is None and old[name] is not None:
                updates[name] = old[name]
        for name in ("title", "composer"):
            if old[f"{name}_locked"] and not new[f"{name}_locked"]:
                updates[name] = old[name]
                updates[f"{name}_locked"] = 1
        if updates:
            assignments = ", ".join(f"{name} = ?" for name in updates)
            conn.execute(
                f"UPDATE scores SET {assignments} WHERE id = ?",
                (*updates.values(), new_id),
            )

        # Drawings, symbols and jump links: both sets stay.
        conn.execute(
            "UPDATE annotations SET score_id = ? WHERE score_id = ?",
            (new_id, old_id),
        )
        # Bookmarks too, except one the target has under the same name
        # on the same page.
        conn.execute(
            "UPDATE bookmarks SET score_id = ? WHERE score_id = ? "
            "AND NOT EXISTS (SELECT 1 FROM bookmarks b WHERE b.score_id = ? "
            "AND b.name = bookmarks.name AND b.page = bookmarks.page)",
            (new_id, old_id, new_id),
        )
        # A file that was copied and then deleted at its old place has moved:
        # it keeps its own tags, not the ones its new folder gave the copy.
        # Unless the user has changed the copy's since.
        old_has_tags = conn.execute(
            "SELECT 1 FROM score_tags WHERE score_id = ? LIMIT 1", (old_id,)
        ).fetchone()
        if new["tags_state"] != TAGS_EDITED and (
                old_has_tags or old["tags_state"] == TAGS_EDITED):
            conn.execute("DELETE FROM score_tags WHERE score_id = ?", (new_id,))
            conn.execute(
                "UPDATE score_tags SET score_id = ? WHERE score_id = ?",
                (new_id, old_id),
            )
            conn.execute(
                "UPDATE scores SET tags_state = ? WHERE id = ?",
                (max(old["tags_state"], TAGS_SETTLED), new_id),
            )
            self._drop_unused_tags()
        # A setlist keeps its place for the score, unless the live score
        # was added to that setlist as well.
        conn.execute(
            "UPDATE setlist_items SET score_id = ? WHERE score_id = ? "
            "AND setlist_id NOT IN "
            "(SELECT setlist_id FROM setlist_items WHERE score_id = ?)",
            (new_id, old_id, new_id),
        )
        # Whatever is left on the old row goes with it.
        conn.execute("DELETE FROM scores WHERE id = ?", (old_id,))

    # ------------------------------------------------------------------ tags

    def all_tags(self) -> list[tuple[str, int]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.name, COUNT(st.score_id) AS n FROM tags t "
                "LEFT JOIN score_tags st ON st.tag_id = t.id "
                "GROUP BY t.id ORDER BY t.name COLLATE NOCASE"
            ).fetchall()
            return [(r["name"], r["n"]) for r in rows]

    def set_tags(self, score_id: int, names: Sequence[str]) -> None:
        with self._lock, self._conn as conn:
            wanted = set(self._tag_ids(names))
            has = {r["tag_id"] for r in conn.execute(
                "SELECT tag_id FROM score_tags WHERE score_id = ?", (score_id,)
            )}
            # Saving Edit Score without touching the tags is no edit of them.
            self._write_tags(
                [(score_id, tag_id) for tag_id in has - wanted],
                [(score_id, tag_id) for tag_id in wanted - has],
            )

    def edit_tags(
        self,
        score_ids: Iterable[int],
        add: Sequence[str] = (),
        remove: Sequence[str] = (),
    ) -> int:
        """Add tags to, and remove tags from, many scores in one transaction.

        Every other tag stays as it is on each score. Returns how many
        scores changed.
        """
        # Added wins over removed, should a tag be in both.
        gone = {name.strip().casefold() for name in remove}
        gone -= {name.strip().casefold() for name in add}
        with self._lock, self._conn as conn:
            known = {r["id"] for r in conn.execute("SELECT id FROM scores")}
            ids = [i for i in dict.fromkeys(score_ids) if i in known]
            if not ids:
                return 0
            has: dict[int, set[int]] = {i: set() for i in ids}
            for row in conn.execute("SELECT score_id, tag_id FROM score_tags"):
                if row["score_id"] in has:
                    has[row["score_id"]].add(row["tag_id"])
            unwanted = [
                r["id"] for r in conn.execute("SELECT id, name FROM tags")
                if r["name"].casefold() in gone
            ]
            wanted = self._tag_ids(add)
            deletes = [(i, t) for i in ids for t in unwanted if t in has[i]]
            inserts = [(i, t) for i in ids for t in wanted if t not in has[i]]
            return self._write_tags(deletes, inserts)

    def add_tags(self, plan: Mapping[int, Sequence[str]]) -> int:
        """Add each score's own list of tags, in one transaction. Returns how
        many scores changed."""
        with self._lock, self._conn as conn:
            has = {
                (r["score_id"], r["tag_id"])
                for r in conn.execute("SELECT score_id, tag_id FROM score_tags")
            }
            known = {r["id"] for r in conn.execute("SELECT id FROM scores")}
            names = merge_tags([], [n for tags in plan.values() for n in tags])
            ids = dict(zip([n.casefold() for n in names], self._tag_ids(names),
                           strict=True))
            wanted = {
                (score_id, ids[name.strip().casefold()])
                for score_id, tags in plan.items() if score_id in known
                for name in tags if name.strip()
            }
            return self._write_tags([], sorted(wanted - has))

    def _write_tags(self, deletes: Sequence[tuple[int, int]],
                    inserts: Sequence[tuple[int, int]]) -> int:
        """Change (score id, tag id) pairs for the user; returns how many
        scores that is. The caller holds the transaction."""
        conn = self._conn
        conn.executemany(
            "DELETE FROM score_tags WHERE score_id = ? AND tag_id = ?", deletes
        )
        conn.executemany(
            "INSERT INTO score_tags (score_id, tag_id) VALUES (?, ?)", inserts
        )
        changed = {score_id for score_id, _tag in (*deletes, *inserts)}
        conn.executemany(
            "UPDATE scores SET tags_state = ? WHERE id = ?",
            [(TAGS_EDITED, score_id) for score_id in changed],
        )
        self._drop_unused_tags()
        return len(changed)

    # ----------------------------------------------------------- folder tags

    def folder_tags(self) -> dict[str, FolderTags]:
        """The library folders that give tags to their scores, by path."""
        with self._lock:
            rows = self._conn.execute("SELECT * FROM folder_tags").fetchall()
        return {
            r["path"]: FolderTags(tuple(json.loads(r["tags"])), bool(r["subfolders"]))
            for r in rows
        }

    def set_folder_tags(self, folder: Path, rule: FolderTags) -> None:
        """Set, or with an empty rule remove, what a folder gives."""
        with self._lock, self._conn as conn:
            conn.execute("DELETE FROM folder_tags WHERE path = ?", (str(folder),))
            if rule:
                conn.execute(
                    "INSERT INTO folder_tags (path, tags, subfolders) "
                    "VALUES (?, ?, ?)",
                    (str(folder), json.dumps(list(rule.tags), ensure_ascii=False),
                     int(rule.subfolders)),
                )

    def move_folder_tags(self, old: Path, new: Path) -> None:
        """A folder was chosen again and has another path now."""
        rules = self.folder_tags()
        if str(old) == str(new) or str(old) not in rules:
            return
        if str(new) not in rules:
            self.set_folder_tags(new, rules[str(old)])
        self.set_folder_tags(old, FolderTags())

    def _tag_ids(self, names: Iterable[str]) -> list[int]:
        """The ids of these tags, creating the ones that are new. Matches in
        any case, also outside ASCII, where SQLite's NOCASE does not."""
        conn = self._conn
        ids = {
            r["name"].casefold(): r["id"]
            for r in conn.execute("SELECT id, name FROM tags")
        }
        out = []
        for name in merge_tags([], names):
            key = name.casefold()
            if key not in ids:
                ids[key] = conn.execute(
                    "INSERT INTO tags (name) VALUES (?)", (name,)
                ).lastrowid
            out.append(ids[key])
        return out

    def _drop_unused_tags(self) -> None:
        self._conn.execute(
            "DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM score_tags)"
        )

    # -------------------------------------------------------------- setlists

    def all_setlists(self) -> list[Setlist]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT s.*, COUNT(i.id) AS n FROM setlists s "
                "LEFT JOIN setlist_items i ON i.setlist_id = s.id "
                "GROUP BY s.id ORDER BY s.name COLLATE NOCASE"
            ).fetchall()
            return [
                Setlist(r["id"], r["name"], r["created"], r["last_opened"], r["n"])
                for r in rows
            ]

    def create_setlist(self, name: str) -> int:
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO setlists (name, created) VALUES (?, ?)",
                (name, time.time()),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def rename_setlist(self, setlist_id: int, name: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE setlists SET name = ? WHERE id = ?", (name, setlist_id)
            )
            self._conn.commit()

    def delete_setlist(self, setlist_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM setlists WHERE id = ?", (setlist_id,))
            self._conn.commit()

    def setlist_scores(self, setlist_id: int) -> list[Score]:
        """In playing order. A score that is in the setlist twice is the same
        object both times, so a change to one shows on the other."""
        with self._lock:
            tags = self._tags_map()
            rows = self._conn.execute(
                "SELECT sc.* FROM setlist_items i "
                "JOIN scores sc ON sc.id = i.score_id "
                "WHERE i.setlist_id = ? ORDER BY i.position",
                (setlist_id,),
            ).fetchall()
            scores = {
                r["id"]: Score.from_row(r, tags.get(r["id"], ())) for r in rows
            }
            return [scores[r["id"]] for r in rows]

    # ----------------------------------------------------------- annotations

    def annotations_for(self, score_id: int, page: int) -> list[Annotation]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM annotations WHERE score_id = ? AND page = ? "
                "ORDER BY id",
                (score_id, page),
            ).fetchall()
            return [Annotation.from_row(r) for r in rows]

    def links_for(self, score_id: int) -> list[Annotation]:
        """Every jump link in a score, whichever page it starts on."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM annotations WHERE score_id = ? AND kind = ? "
                "ORDER BY page, id",
                (score_id, Annotation.LINK),
            ).fetchall()
            return [Annotation.from_row(r) for r in rows]

    def annotated_pages(self, score_id: int) -> set[int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT page FROM annotations WHERE score_id = ?",
                (score_id,),
            ).fetchall()
            return {r["page"] for r in rows}

    def add_annotation(self, annotation: Annotation) -> int:
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO annotations (score_id, page, kind, color, width, "
                "data, created) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (annotation.score_id, annotation.page, annotation.kind,
                 annotation.color, annotation.width, annotation.encoded_data(),
                 annotation.created),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    # ------------------------------------------------------------ bookmarks

    def bookmarks_for(self, score_id: int) -> list[Bookmark]:
        """A score's bookmarks in the order they come in the music."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM bookmarks WHERE score_id = ? "
                "ORDER BY page, y, id",
                (score_id,),
            ).fetchall()
            return [Bookmark.from_row(r) for r in rows]

    def add_bookmark(self, bookmark: Bookmark) -> int:
        name = bookmark.name.strip()
        if not name:
            raise ValueError("a bookmark needs a name")
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO bookmarks (score_id, name, page, x, y, created) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (bookmark.score_id, name, bookmark.page,
                 min(max(bookmark.x, 0.0), 1.0), min(max(bookmark.y, 0.0), 1.0),
                 bookmark.created),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def rename_bookmark(self, bookmark_id: int, name: str) -> None:
        name = name.strip()
        if not name:
            raise ValueError("a bookmark needs a name")
        with self._lock:
            self._conn.execute(
                "UPDATE bookmarks SET name = ? WHERE id = ?", (name, bookmark_id)
            )
            self._conn.commit()

    def delete_bookmark(self, bookmark_id: int) -> Optional[Bookmark]:
        """Remove a bookmark, returning it so the delete can be undone."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM bookmarks WHERE id = ?", (bookmark_id,)
            ).fetchone()
            if row is None:
                return None
            self._conn.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,))
            self._conn.commit()
            return Bookmark.from_row(row)

    def delete_annotations(self, ids: Sequence[int]) -> None:
        if not ids:
            return
        with self._lock:
            placeholders = ",".join("?" * len(ids))
            self._conn.execute(
                f"DELETE FROM annotations WHERE id IN ({placeholders})", list(ids)
            )
            self._conn.commit()

    def clear_annotations(self, score_id: int, *pages: int) -> list[Annotation]:
        """Wipe the given pages, returning what was removed so it can be undone."""
        existing = [
            annotation
            for page in dict.fromkeys(pages)
            for annotation in self.annotations_for(score_id, page)
        ]
        self.delete_annotations([a.id for a in existing])
        return existing

    def add_to_setlist(self, setlist_id: int, score_id: int) -> None:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS pos "
                "FROM setlist_items WHERE setlist_id = ?",
                (setlist_id,),
            ).fetchone()
            self._conn.execute(
                "INSERT INTO setlist_items (setlist_id, score_id, position) "
                "VALUES (?, ?, ?)",
                (setlist_id, score_id, row["pos"]),
            )
            self._conn.commit()

    def set_setlist_order(self, setlist_id: int, score_ids: Sequence[int]) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM setlist_items WHERE setlist_id = ?", (setlist_id,)
            )
            for position, score_id in enumerate(score_ids):
                self._conn.execute(
                    "INSERT INTO setlist_items (setlist_id, score_id, position) "
                    "VALUES (?, ?, ?)",
                    (setlist_id, score_id, position),
                )
            self._conn.commit()
