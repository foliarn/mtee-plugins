"""The cue track number of a tracklist entry (``Chapter.ref``) survives storage and sorting."""

from __future__ import annotations

import pytest

from mtee.plugins.api import Chapter  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox import index  # pyright: ignore[reportMissingImports]


def test_ref_survives_the_json_round_trip() -> None:
    tracklist = [
        Chapter(start_seconds=60.0, title="B", artist="Y", track_id="t2", ref="2"),
        Chapter(start_seconds=0.0, title="A", artist="X", track_id="", ref="1"),
    ]
    restored = index._from_json(index._to_json(tracklist))
    assert [(chapter.start_seconds, chapter.ref) for chapter in restored] == [
        (0.0, "1"),
        (60.0, "2"),
    ]


def test_first_appearances_keeps_the_ref_of_the_kept_entry() -> None:
    tracklist = [
        Chapter(start_seconds=0.0, title="A", ref="1"),
        Chapter(start_seconds=30.0, title="B", ref="2"),
        Chapter(start_seconds=90.0, title="A", ref="3"),
    ]
    kept = index.first_appearances(tracklist)
    assert [(chapter.title, chapter.ref) for chapter in kept] == [("A", "1"), ("B", "2")]


def test_a_stored_tracklist_without_ref_is_unreadable_so_it_is_read_again() -> None:
    # chapters() treats a KeyError as an unreadable stored tracklist and reads the sheet again.
    stored = '[{"start": 0.0, "title": "A", "artist": "", "track_id": ""}]'
    with pytest.raises(KeyError):
        index._from_json(stored)
