-- SPDX-License-Identifier: GPL-3.0-or-later
-- A library written by Leggio 0.4.4 (schema 4), for the migration test.
BEGIN TRANSACTION;
CREATE TABLE annotations (
  id       INTEGER PRIMARY KEY,
  score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
  page     INTEGER NOT NULL,
  kind     TEXT    NOT NULL,   -- 'ink' | 'symbol' | 'link'
  color    TEXT    NOT NULL,   -- #rrggbb or #rrggbbaa
  width    REAL    NOT NULL,   -- stroke width as a fraction of page width
  data     TEXT    NOT NULL,   -- JSON payload, see models.Annotation
  created  REAL    NOT NULL
);
INSERT INTO "annotations" VALUES(1,1,0,'ink','#d92626',0.0032,'{"points":[[0.1,0.1],[0.2,0.2]]}',11.0);
INSERT INTO "annotations" VALUES(2,1,1,'symbol','#2b2b2b',0.0,'{"glyph":"coda","x":0.5,"y":0.5,"size":0.05}',12.0);
INSERT INTO "annotations" VALUES(3,2,3,'link','#1c71d8',0.0,'{"x":0.5,"y":0.9,"target_page":0,"tx":0.1,"ty":0.1}',13.0);
CREATE TABLE bookmarks (
  id       INTEGER PRIMARY KEY,
  score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
  name     TEXT    NOT NULL,
  page     INTEGER NOT NULL,
  x        REAL    NOT NULL,
  y        REAL    NOT NULL,
  created  REAL    NOT NULL
);
INSERT INTO "bookmarks" VALUES(1,1,'Trio',2,0.5,0.25,10.0);
CREATE TABLE score_tags (
  score_id INTEGER NOT NULL REFERENCES scores(id) ON DELETE CASCADE,
  tag_id   INTEGER NOT NULL REFERENCES tags(id)   ON DELETE CASCADE,
  PRIMARY KEY (score_id, tag_id)
);
INSERT INTO "score_tags" VALUES(1,1);
INSERT INTO "score_tags" VALUES(1,2);
INSERT INTO "score_tags" VALUES(1,3);
INSERT INTO "score_tags" VALUES(2,1);
CREATE TABLE scores (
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
  night_mode      INTEGER NOT NULL DEFAULT 0
);
INSERT INTO "scores" VALUES(1,'/music/Bach/Aria.pdf','Goldberg Aria','J. S. Bach',4,1000,1.0,'k1',1.0,100.0,2,0.5,0,0.1,0.1,0.9,0.9,0,NULL,NULL,0,1,0,1);
INSERT INTO "scores" VALUES(2,'/music/Sonata.pdf','Sonata',NULL,4,1000,1.0,'k2',1.0,NULL,0,0.0,0,NULL,NULL,NULL,NULL,1,NULL,NULL,0,0,0,0);
INSERT INTO "scores" VALUES(3,'/music/Etude.pdf','Etude',NULL,4,1000,1.0,'k3',1.0,NULL,0,0.0,0,NULL,NULL,NULL,NULL,1,NULL,NULL,0,0,0,0);
CREATE TABLE setlist_items (
  id         INTEGER PRIMARY KEY,
  setlist_id INTEGER NOT NULL REFERENCES setlists(id) ON DELETE CASCADE,
  score_id   INTEGER NOT NULL REFERENCES scores(id)   ON DELETE CASCADE,
  position   INTEGER NOT NULL
);
INSERT INTO "setlist_items" VALUES(1,1,2,0);
INSERT INTO "setlist_items" VALUES(2,1,1,1);
CREATE TABLE setlists (
  id          INTEGER PRIMARY KEY,
  name        TEXT NOT NULL,
  created     REAL NOT NULL,
  last_opened REAL
);
INSERT INTO "setlists" VALUES(1,'Christmas',1.0,NULL);
CREATE TABLE tags (
  id   INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
INSERT INTO "tags" VALUES(1,'Piano');
INSERT INTO "tags" VALUES(2,'Übung');
INSERT INTO "tags" VALUES(3,'Rock & Pop');
CREATE INDEX idx_scores_title       ON scores(title);
CREATE INDEX idx_scores_composer    ON scores(composer);
CREATE INDEX idx_scores_content_key ON scores(content_key);
CREATE INDEX idx_setlist_items ON setlist_items(setlist_id, position);
CREATE INDEX idx_annotations ON annotations(score_id, page);
CREATE INDEX idx_bookmarks ON bookmarks(score_id, page);
COMMIT;
PRAGMA user_version = 4;
