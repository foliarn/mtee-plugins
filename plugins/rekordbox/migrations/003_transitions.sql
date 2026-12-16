-- Rekordbox plugin, plan 148 P1: saved transitions and the groups they are filed in.

-- A transition is a moment of a recording (``position_seconds``) with the two entries around it:
-- A (from_title, from_artist) and B (to_title, to_artist). Empty A or B is allowed.
CREATE TABLE rekordbox_transition (
    id TEXT PRIMARY KEY,
    track_id TEXT NOT NULL,
    position_seconds REAL NOT NULL,
    from_title TEXT NOT NULL DEFAULT '',
    from_artist TEXT NOT NULL DEFAULT '',
    to_title TEXT NOT NULL DEFAULT '',
    to_artist TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX rekordbox_transition_track ON rekordbox_transition (track_id);

-- The groups, like playlists. ``fixed`` 1 is the group "saved", which holds every transition;
-- it is created here and can be neither renamed nor deleted.
CREATE TABLE rekordbox_transition_group (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    position INTEGER NOT NULL,
    fixed INTEGER NOT NULL DEFAULT 0
);
INSERT INTO rekordbox_transition_group (id, name, position, fixed)
    VALUES ('saved', 'Saved transitions', 0, 1);

-- The transitions of each group, in the order of ``position`` (ascending). A transition is in a
-- group once; deleting either side removes the link.
CREATE TABLE rekordbox_group_item (
    group_id TEXT NOT NULL REFERENCES rekordbox_transition_group (id) ON DELETE CASCADE,
    transition_id TEXT NOT NULL REFERENCES rekordbox_transition (id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (group_id, transition_id)
);
CREATE INDEX rekordbox_group_item_transition ON rekordbox_group_item (transition_id);
CREATE INDEX rekordbox_group_item_order ON rekordbox_group_item (group_id, position);
