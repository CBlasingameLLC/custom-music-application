-- The year MusicBrainz gives for an album (its first release), kept so that songs that say a year that cannot be right (1970, what a program writes when it does not know) can be given the real one
-- without asking again. One row for each album the library has been asked about, named as the library names it (the album artist and the album, folded: case, accents, spaces, punctuation and
-- the words of an edition taken out, as `tracklists` does). `found` has the year; `none` says MusicBrainz was asked and had nothing that fits (it is asked again after a month).
CREATE TABLE album_years (
  artist_key TEXT NOT NULL,
  album_key  TEXT NOT NULL,
  artist     TEXT NOT NULL,
  album      TEXT NOT NULL,
  status     TEXT NOT NULL CHECK (status IN ('found', 'none')),
  year       INTEGER,
  group_mbid TEXT NOT NULL DEFAULT '',
  fetched_at TEXT NOT NULL,
  PRIMARY KEY (artist_key, album_key)
);
