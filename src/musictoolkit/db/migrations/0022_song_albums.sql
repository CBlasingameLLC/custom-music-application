-- What MusicBrainz says of the albums a song is on, kept so that a song that has lost its album (its Album is empty, or only its own title: a single from a store, a download) can be given the
-- real one without asking again. One row for each song the library has asked about, named as the library names it (the artist before the guests and the title without its brackets,
-- folded: case, accents, spaces and punctuation taken out). `candidates` is JSON: for each recording of MusicBrainz that is the song, its length and the albums it is on (see ingest/realalbum.py),
-- so that choosing between them is done by the program and can be done again by a better rule without asking again. `found` has candidates; `none` says MusicBrainz was asked and had
-- nothing that fits (it is asked again after a month).
CREATE TABLE song_albums (
  artist_key TEXT NOT NULL,
  title_key  TEXT NOT NULL,
  artist     TEXT NOT NULL,
  title      TEXT NOT NULL,
  status     TEXT NOT NULL CHECK (status IN ('found', 'none')),
  candidates TEXT NOT NULL DEFAULT '[]',
  fetched_at TEXT NOT NULL,
  PRIMARY KEY (artist_key, title_key)
);
