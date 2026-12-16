-- Rekordbox plugin, plan 147 B5: the rekordbox.xml node that each exported playlist owns.

-- ``node_name`` is the name of the playlist node written in the file, so that a renamed playlist
-- replaces its old node when it is exported again.
CREATE TABLE rekordbox_export (
    playlist_id TEXT PRIMARY KEY,
    node_name TEXT NOT NULL
);
