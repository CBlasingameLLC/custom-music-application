-- Songs a person dealt with by hand, one at a time.
--
-- hidden_songs: songs taken out of the library without touching their files. A scan leaves a file whose path is here out of the library (as it does a file
-- outside the library folders); showing it again takes its row away. Keyed by the path, as a scan finds files by path.
-- placed_songs: songs a person moved to the album they belong to. The fixes of albums (Fix albums, Real albums, the works cut into pieces, Fix everything) leave these
-- songs alone, so that a fix cannot move them back; `batch_id` is the undoable tag edit that moved them (undoing it takes the mark away too).
CREATE TABLE hidden_songs (
  file_path TEXT PRIMARY KEY,
  label     TEXT NOT NULL,
  hidden_at TEXT NOT NULL
);

CREATE TABLE placed_songs (
  track_id     INTEGER PRIMARY KEY,
  label        TEXT NOT NULL,
  album        TEXT NOT NULL,
  album_artist TEXT NOT NULL,
  batch_id     TEXT,
  placed_at    TEXT NOT NULL
);
