-- Rekordbox plugin, plan 147 B3: the tracklist of each recording, read from its .cue sheet.

-- One row per library track that a .cue sheet describes. ``chapters_json`` is the list of the
-- sheet's tracks, in cue order: {"start", "title", "artist", "track_id"}. ``cue_mtime_ns`` and
-- ``cue_size`` tell whether the sheet changed since it was read.
CREATE TABLE rekordbox_cue (
    track_id TEXT PRIMARY KEY,
    cue_path TEXT NOT NULL,
    cue_mtime_ns INTEGER NOT NULL,
    cue_size INTEGER NOT NULL,
    chapters_json TEXT NOT NULL
);
