-- When an episode was last listened to: every report of where listening has got to puts the time here. "Continue listening" (the home page, and the page of the podcasts) shows what
-- was listened to last first. An episode that was started before this existed has no time; it comes after the ones that have one.
ALTER TABLE podcast_episodes ADD COLUMN listened_at TEXT;

-- The episodes that are started and not finished are few, and are asked for at every opening of the home page.
CREATE INDEX idx_episodes_started ON podcast_episodes(listened_at DESC) WHERE played = 0 AND position_seconds > 0;
