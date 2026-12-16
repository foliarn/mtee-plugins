"""The index of the cue sheets: pairing, storage, linking, re-reading and removal.

The context is a real ``PluginContext`` over a real ``Database`` in ``tmp_path`` (the core
migrations, then the plugin's own, applied as the loader applies them). The library is a fake
that keeps ``LibraryTrack`` values in memory. Cue sheets and audio stand-ins are written to
``tmp_path``; no audio is ever opened.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock

import pytest

from mtee.persistence.database import Database, discover_migrations
from mtee.plugins.api import (  # pyright: ignore[reportMissingImports]
    JobContext,
    JobId,
    LibraryAccess,
    LibraryRoot,
    LibraryTrack,
    PluginContext,
)
from mtee.plugins.rekordbox import index  # pyright: ignore[reportMissingImports]

PLUGIN_ID = "rekordbox"
MIGRATIONS = Path(__file__).resolve().parents[2] / "plugins" / "rekordbox" / "migrations"


class FakeLibrary:
    """The three reads of ``LibraryAccess`` that the index makes, over in-memory tracks."""

    def __init__(self) -> None:
        self.tracks_by_id: dict[str, LibraryTrack] = {}
        self.root_paths: list[Path] = []

    def add(
        self, track_id: str, path: Path, title: str, artists: Sequence[str] = ()
    ) -> LibraryTrack:
        track = LibraryTrack(
            track_id=track_id,
            path=path,
            title=title,
            artists=tuple(artists),
            album="",
            duration_us=0,
            readable=True,
        )
        self.tracks_by_id[track_id] = track
        return track

    def remove(self, track_id: str) -> None:
        del self.tracks_by_id[track_id]

    def track_ids(self) -> list[str]:
        return list(self.tracks_by_id)

    def tracks(self, track_ids: Sequence[str]) -> list[LibraryTrack]:
        return [
            self.tracks_by_id[track_id] for track_id in track_ids if track_id in self.tracks_by_id
        ]

    def roots(self) -> list[LibraryRoot]:
        return [LibraryRoot(root_id=str(path), path=path) for path in self.root_paths]


class Harness:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.library = FakeLibrary()
        database = Database(base / "mtee.sqlite3")
        database.migrate()
        database.migrate_plugin(PLUGIN_ID, discover_migrations(MIGRATIONS))
        self.context = PluginContext(
            plugin_id=PLUGIN_ID,
            database=database,
            library=cast(LibraryAccess, self.library),
            playlists=MagicMock(),
            jobs=MagicMock(),
            files=MagicMock(),
            settings=MagicMock(),
            base_dir=base / "plugin-data" / PLUGIN_ID,
            notify=lambda text: None,
            log=logging.getLogger("tests.rekordbox"),
        )

    def job(self) -> JobContext:
        return JobContext(JobId(uuid.uuid4()), MagicMock())

    def index(self) -> None:
        """Index every library folder, as the startup task does."""
        index.index_all(self.context, self.job())


def _write(path: Path, data: bytes = b"") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _cue(disc_file: str, tracks: Sequence[tuple[str, str, str, str]]) -> bytes:
    """A Rekordbox-style sheet: ``tracks`` are (title, performer, FILE, INDEX 01 time)."""
    lines = [
        'REM RECORDED_BY "rekordbox-dj"',
        'PERFORMER "foliarn"',
        f'FILE "{disc_file}" WAVE',
    ]
    for number, (title, performer, file, start) in enumerate(tracks, start=1):
        lines.append(f"TRACK {number:02d} AUDIO")
        lines.append(f'TITLE "{title}"')
        if performer:
            lines.append(f'PERFORMER "{performer}"')
        if file:
            lines.append(f'FILE "{file}" MP3')
        lines.append(f"INDEX 01 {start}")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


FUN_TRACKS = [
    ("Intro", "", "", "00:00:00"),
    ("Pushing", "MPH", "", "00:09:04"),
    ("Last", "", "", "01:02:50"),
]


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path / "data")


@pytest.fixture
def music(tmp_path: Path) -> Path:
    folder = tmp_path / "Music"
    folder.mkdir()
    return folder


def _recording(music: Path, harness: Harness, track_id: str = "rec") -> tuple[Path, Path]:
    """A recording with its cue and the library track that is its audio."""
    folder = music / "FUN IMPRO"
    audio = _write(folder / "foliarn - 01 FUN IMPRO.wav")
    cue = _write(folder / "01 FUN IMPRO.cue", _cue("01 FUN IMPRO.wav", FUN_TRACKS))
    harness.library.add(track_id, audio, "01 FUN IMPRO", ["foliarn"])
    harness.library.root_paths = [music]
    return audio, cue


def test_indexed_recording_has_chapters_at_the_cue_times(music: Path, harness: Harness) -> None:
    _recording(music, harness)
    harness.index()

    assert index.has_chapters(harness.context, ["rec", "other"]) == {"rec"}
    starts = [chapter.start_seconds for chapter in index.chapters(harness.context, "rec")]
    assert starts == [0.0, 544.0, 3770.0]
    assert [chapter.title for chapter in index.chapters(harness.context, "rec")] == [
        "Intro",
        "Pushing",
        "Last",
    ]
    assert index.chapters(harness.context, "rec")[1].artist == "MPH"


@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param(lambda path: path.as_posix(), id="forward-slashes"),
        pytest.param(lambda path: path.as_posix().upper(), id="forward-slashes-upper-case"),
        pytest.param(lambda path: str(path).lower(), id="backslashes-lower-case"),
    ],
)
def test_linked_by_file_path_whatever_the_slashes_and_case(
    music: Path, harness: Harness, spelling: Callable[[Path], str]
) -> None:
    _recording(music, harness)
    target = harness.library.add("lib-pushing", music / "store" / "Pushing.mp3", "Pushing", ["MPH"])
    _write(
        music / "FUN IMPRO" / "01 FUN IMPRO.cue",
        _cue("01 FUN IMPRO.wav", [("Pushing", "", spelling(target.path), "00:09:04")]),
    )
    harness.index()

    linked = index.chapters(harness.context, "rec")
    assert [chapter.track_id for chapter in linked] == ["lib-pushing"]


def test_linked_by_unique_title_and_artist(music: Path, harness: Harness) -> None:
    _recording(music, harness)
    harness.library.add("lib-mph", music / "store" / "a.mp3", "pushing", ["mph"])
    harness.library.add("lib-other", music / "store" / "b.mp3", "Pushing", ["Someone else"])
    harness.index()

    pushing = index.chapters(harness.context, "rec")[1]
    assert pushing.track_id == "lib-mph"


def test_no_link_when_title_and_artist_are_ambiguous(music: Path, harness: Harness) -> None:
    _recording(music, harness)
    harness.library.add("lib-a", music / "store" / "a.mp3", "Pushing", ["MPH"])
    harness.library.add("lib-b", music / "store" / "b.mp3", "Pushing", ["MPH"])
    harness.index()

    assert index.chapters(harness.context, "rec")[1].track_id == ""


def test_title_without_performer_links_by_artist_dash_title(music: Path, harness: Harness) -> None:
    folder = music / "FREE"
    _write(folder / "free.wav")
    _write(folder / "free.cue", _cue("free.wav", [("ROBUISTT - FREEDOM DUB", "", "", "00:00:30")]))
    harness.library.add("rec", folder / "free.wav", "free", [])
    harness.library.add("lib-dub", music / "store" / "dub.mp3", "FREEDOM DUB", ["robuistt"])
    harness.library.root_paths = [music]
    harness.index()

    entry = index.chapters(harness.context, "rec")[0]
    assert entry.track_id == "lib-dub"
    assert entry.artist == ""


def test_title_alone_never_links_without_performer(music: Path, harness: Harness) -> None:
    folder = music / "FREE"
    _write(folder / "free.wav")
    _write(folder / "free.cue", _cue("free.wav", [("FREEDOM DUB", "", "", "00:00:30")]))
    harness.library.add("rec", folder / "free.wav", "free", [])
    harness.library.add("lib-dub", music / "store" / "dub.mp3", "FREEDOM DUB", ["ROBUISTT"])
    harness.library.root_paths = [music]
    harness.index()

    assert index.chapters(harness.context, "rec")[0].track_id == ""


def test_changed_cue_is_read_again_when_its_tracklist_is_asked(
    music: Path, harness: Harness
) -> None:
    _, cue = _recording(music, harness)
    harness.index()
    assert len(index.chapters(harness.context, "rec")) == 3

    cue.write_bytes(_cue("01 FUN IMPRO.wav", [("Only", "MPH", "", "00:00:05")]))
    os.utime(cue, ns=(cue.stat().st_atime_ns, cue.stat().st_mtime_ns + 1_000_000_000))

    entries = index.chapters(harness.context, "rec")
    assert [(entry.title, entry.start_seconds) for entry in entries] == [("Only", 5.0)]


def test_deleted_cue_removes_its_row_when_asked(music: Path, harness: Harness) -> None:
    _, cue = _recording(music, harness)
    harness.index()

    cue.unlink()

    assert index.chapters(harness.context, "rec") == []
    assert index.has_chapters(harness.context, ["rec"]) == set()


def test_deleted_cue_removes_its_row_on_the_next_index(music: Path, harness: Harness) -> None:
    _, cue = _recording(music, harness)
    harness.index()

    cue.unlink()
    harness.index()

    assert index.has_chapters(harness.context, ["rec"]) == set()


def test_malformed_cue_is_skipped_and_logged(
    music: Path, harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    _recording(music, harness)
    broken_folder = music / "BROKEN"
    _write(broken_folder / "bad.wav")
    _write(broken_folder / "bad.cue", b"REM nothing here\r\n")
    harness.library.add("bad", broken_folder / "bad.wav", "bad", [])

    with caplog.at_level(logging.WARNING, logger="tests.rekordbox"):
        harness.index()

    assert index.has_chapters(harness.context, ["bad", "rec"]) == {"rec"}
    assert "skipped" in caplog.text


def test_track_not_in_the_library_is_ignored(music: Path, harness: Harness) -> None:
    folder = music / "ORPHAN"
    _write(folder / "foliarn - 01 ORPHAN.wav")
    _write(folder / "01 ORPHAN.cue", _cue("01 ORPHAN.wav", FUN_TRACKS))
    harness.library.root_paths = [music]

    harness.index()

    assert index.has_chapters(harness.context, ["anything"]) == set()


def test_track_that_left_the_library_loses_its_row(music: Path, harness: Harness) -> None:
    _recording(music, harness)
    harness.index()

    harness.library.remove("rec")
    harness.index()

    assert index.has_chapters(harness.context, ["rec"]) == set()


def test_cancelled_index_stores_nothing(music: Path, harness: Harness) -> None:
    _recording(music, harness)
    job = harness.job()
    job.request_cancel()

    index.index_root(harness.context, music, job)

    assert index.has_chapters(harness.context, ["rec"]) == set()


def test_hidden_folder_is_not_indexed(music: Path, harness: Harness) -> None:
    hidden = music / ".trash"
    _write(hidden / "foliarn - 01 H.wav")
    _write(hidden / "01 H.cue", _cue("01 H.wav", FUN_TRACKS))
    harness.library.add("hidden", hidden / "foliarn - 01 H.wav", "H", ["foliarn"])
    harness.library.root_paths = [music]

    harness.index()

    assert index.has_chapters(harness.context, ["hidden"]) == set()


def test_index_all_indexes_every_root(tmp_path: Path, harness: Harness) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    for folder, name in ((first, "one"), (second, "two")):
        _write(folder / name / f"foliarn - 01 {name}.wav")
        _write(folder / name / f"01 {name}.cue", _cue(f"01 {name}.wav", FUN_TRACKS))
    harness.library.add("one", first / "one" / "foliarn - 01 one.wav", "one", ["foliarn"])
    harness.library.add("two", second / "two" / "foliarn - 01 two.wav", "two", ["foliarn"])
    harness.library.root_paths = [first, second]

    index.index_all(harness.context, harness.job())

    assert index.has_chapters(harness.context, ["one", "two"]) == {"one", "two"}


def test_has_chapters_reads_long_lists_in_chunks(music: Path, harness: Harness) -> None:
    _recording(music, harness)
    harness.index()
    many = [f"missing-{number}" for number in range(1200)] + ["rec"]

    assert index.has_chapters(harness.context, many) == {"rec"}
