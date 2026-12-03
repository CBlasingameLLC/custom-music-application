-- Album tracklists: what MusicBrainz says an album holds, kept so that an album the library has in part can be listed with the songs that are not there, and so that its songs are in the order the artist
-- put them in (which no tag says when the songs have no track numbers).
--
-- One row for each album the library has, named as the library names it (the album artist and the album, folded: case, accents, spaces, punctuation and the words of an edition taken out, so that the
-- row is found again when the tags are spelt a little differently). `found` has the tracks of the release that was taken for the album; `none` says MusicBrainz was asked and had nothing that fits (it is
-- not asked again for a month, unless the person asks). `songs` is how many songs the library had of the album at that time.
CREATE TABLE tracklists (
  id           INTEGER PRIMARY KEY,
  artist_key   TEXT NOT NULL,
  album_key    TEXT NOT NULL,
  artist       TEXT NOT NULL,
  album        TEXT NOT NULL,
  status       TEXT NOT NULL CHECK (status IN ('found', 'none')),
  release_mbid TEXT NOT NULL DEFAULT '',
  group_mbid   TEXT NOT NULL DEFAULT '',
  title        TEXT NOT NULL DEFAULT '',
  year         INTEGER,
  songs        INTEGER NOT NULL DEFAULT 0,
  fetched_at   TEXT NOT NULL,
  UNIQUE (artist_key, album_key)
);

CREATE TABLE tracklist_tracks (
  tracklist_id INTEGER NOT NULL REFERENCES tracklists(id) ON DELETE CASCADE,
  disc         INTEGER NOT NULL,
  position     INTEGER NOT NULL,
  title        TEXT NOT NULL,
  length_ms    INTEGER NOT NULL DEFAULT 0,
  recording    TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (tracklist_id, disc, position)
);

-- Where a song is on its album, when a tracklist says so (the disc and the number on it): an album is listed, and played, in this order and not in the order of the tags, which for songs with no track
-- numbers is the order of their file names.
CREATE TABLE track_order (
  track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
  disc     INTEGER NOT NULL,
  position INTEGER NOT NULL
);
