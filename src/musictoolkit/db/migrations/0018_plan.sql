-- What to get next: the albums a person set aside, and what their Spotify library said when it was imported.
--
-- An album that is set aside ("I have this" somewhere else, or "not interested") is left out of the list from then on. It is kept by the names it was shown under: the list
-- compares names with case, accents and punctuation taken out, and with "(Remastered 2009)" and "(Deluxe)" left off, when it reads these.
CREATE TABLE plan_hidden (
  artist    TEXT NOT NULL,
  album     TEXT NOT NULL,
  reason    TEXT NOT NULL CHECK (reason IN ('have', 'skip')),
  hidden_at TEXT NOT NULL,
  PRIMARY KEY (artist, album)
);

-- What "Your Library" in Spotify's account data holds: the albums saved, the songs liked, the artists followed. It is a picture of one day, so importing a newer one replaces this.
-- A liked song or a saved album says more about what a person wants than a play does, and the list counts it so (a liked song as a few plays, a saved album as a few more).
CREATE TABLE spotify_saved (
  id       INTEGER PRIMARY KEY,
  kind     TEXT NOT NULL CHECK (kind IN ('album', 'song', 'artist')),
  artist   TEXT NOT NULL DEFAULT '',
  album    TEXT NOT NULL DEFAULT '',
  title    TEXT NOT NULL DEFAULT '',
  saved_at TEXT NOT NULL,
  UNIQUE (kind, artist, album, title)
);
