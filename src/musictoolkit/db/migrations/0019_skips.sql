-- Skips: a song that was left before it counted as a play.
--
-- A play is written down only once it has counted (half the song, 10 seconds at the least), so a song that was skipped left no trace at all. The DJ learns from these:
-- a song left inside ten seconds is passed over for a few days and weighs less for a month or two, and the artist weighs a little less for the rest of the sitting.
-- Kept to the second, and only for as long as they are of use (the DJ forgets those more than a year old).
CREATE TABLE track_skips (
  id               INTEGER PRIMARY KEY,
  track_id         INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
  skipped_at_epoch INTEGER NOT NULL,
  ms_heard         INTEGER NOT NULL CHECK (ms_heard >= 0)
);
CREATE INDEX idx_skips_track ON track_skips(track_id, skipped_at_epoch);
CREATE INDEX idx_skips_time ON track_skips(skipped_at_epoch);
