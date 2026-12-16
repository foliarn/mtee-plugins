"""A song cut out and in again is listed once, at its first appearance."""

from __future__ import annotations

from mtee.plugins.api import Chapter
from mtee.plugins.rekordbox.index import (  # pyright: ignore[reportMissingImports]
    first_appearances,
)


def test_a_song_faded_back_in_keeps_only_its_first_entry() -> None:
    tracklist = [
        Chapter(0, "Bass Face"),
        Chapter(19, "Machete"),
        Chapter(89, "Bass Face"),
        Chapter(99, "Machete"),
        Chapter(109, "Let go dub", "Sota"),
        Chapter(142, "machete "),
    ]
    kept = first_appearances(tracklist)
    assert [(c.start_seconds, c.title) for c in kept] == [
        (0, "Bass Face"),
        (19, "Machete"),
        (109, "Let go dub"),
    ]


def test_linked_entries_compare_by_library_track() -> None:
    tracklist = [
        Chapter(10, "Song", "A", "t1"),
        Chapter(0, "Intro", "", "t2"),
        Chapter(30, "Song (renamed in the cue)", "A", "t1"),
        Chapter(40, "Song", "B"),
    ]
    kept = first_appearances(tracklist)
    assert [(c.start_seconds, c.track_id) for c in kept] == [(0, "t2"), (10, "t1"), (40, "")]


def test_same_title_by_another_artist_is_another_song() -> None:
    kept = first_appearances([Chapter(0, "Intro", "A"), Chapter(5, "Intro", "B")])
    assert len(kept) == 2
