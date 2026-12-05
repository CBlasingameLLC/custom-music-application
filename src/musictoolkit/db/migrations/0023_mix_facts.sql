-- What the mixes need to know of the music and the library may not say: the kind of music of an artist, and the year a song first came out. Both are asked of MusicBrainz and kept here, so that nothing
-- is asked twice and nothing is written to the songs. Like the other answers of MusicBrainz that are kept, a row holds what it said (the facts), and the program chooses from it, so that a better
-- rule can choose again without asking again.
--
-- artist_genres: one row for each artist asked about, named as the library names it (the artist before the guests, folded). `tags` is JSON: [[name, how many people gave it], ...] of the artist that
-- fits, as MusicBrainz gave them. `found` has an artist that fits (it may have no tags); `none` says that MusicBrainz had no artist of that name (asked again after a month).
CREATE TABLE artist_genres (
  artist_key TEXT PRIMARY KEY,
  artist     TEXT NOT NULL,
  status     TEXT NOT NULL CHECK (status IN ('found', 'none')),
  tags       TEXT NOT NULL DEFAULT '[]',
  fetched_at TEXT NOT NULL
);

-- song_years: one row for each song asked about (the artist before the guests and the title without its brackets, folded, as for song_albums). `recordings` is JSON: for each recording of
-- MusicBrainz that is the song, its length in milliseconds and the dates of its official releases, whatever they are (an album, a single, a collection): the first of them is the year the song
-- came out. `found` has recordings with a date; `none` says that nothing fits (asked again after a month).
CREATE TABLE song_years (
  artist_key TEXT NOT NULL,
  title_key  TEXT NOT NULL,
  artist     TEXT NOT NULL,
  title      TEXT NOT NULL,
  status     TEXT NOT NULL CHECK (status IN ('found', 'none')),
  recordings TEXT NOT NULL DEFAULT '[]',
  fetched_at TEXT NOT NULL,
  PRIMARY KEY (artist_key, title_key)
);
