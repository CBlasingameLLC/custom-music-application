-- What a person said is wrong, and what is right. The mixes decide what a song is (its kind of music, its decade) from tags that are often missing or wrong, and from what MusicBrainz answered; a
-- person who knows better says so here, and what is said is above all of it. Nothing is written to a song: a mark is the program's knowledge, not the file's.
--
-- kind: what is marked: an `artist` (key: the artist before the guests, folded), an `album` (key: that artist, a bar, and the album with its edition kept, folded) or a `song` (key: its number).
-- label: how the person knows it, for the list ("Frédéric Chopin", "Frédéric Chopin: Nocturnes", "Prelude in C - Frédéric Chopin").
-- field: `family` (value: one of the kinds of music, or `none`: leave it out of the mixes of a kind of music) or `year` (value: the year, or `none`: leave it out of the mixes of a decade).
-- The most particular mark wins: a song's over its album's over its artist's.
CREATE TABLE marks (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  kind       TEXT NOT NULL CHECK (kind IN ('artist', 'album', 'song')),
  key        TEXT NOT NULL,
  label      TEXT NOT NULL,
  field      TEXT NOT NULL CHECK (field IN ('family', 'year')),
  value      TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE (kind, key, field)
);
