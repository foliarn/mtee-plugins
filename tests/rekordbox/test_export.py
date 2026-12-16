"""The export of a playlist: the write sequence, failures, skipped entries and the menu target.

The context is a real ``PluginContext`` over a real ``Database`` in ``tmp_path``, migrated as the
loader migrates it. The library, the playlists, the files and the jobs are fakes. The Recycle Bin
is a folder of ``tmp_path``: ``FakeFiles.recycle_file`` moves a file there, it never deletes one.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import pytest

from mtee.domain.jobs import JobCancelledError  # pyright: ignore[reportMissingImports]
from mtee.persistence.database import Database, discover_migrations
from mtee.plugins.api import (  # pyright: ignore[reportMissingImports]
    JobContext,
    JobId,
    LibraryAccess,
    LibraryTrack,
    PlaylistAccess,
    PlaylistEntry,
    PlaylistExportTarget,
    PlaylistSnapshot,
    PluginContext,
)
from mtee.plugins.rekordbox import export  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.xml_export import (  # pyright: ignore[reportMissingImports]
    ForeignXmlError,
    location_of,
)

PLUGIN_ID = "rekordbox"
MIGRATIONS = Path(__file__).resolve().parents[2] / "plugins" / "rekordbox" / "migrations"
PLAYLIST = "playlist-1"


class FakeLibrary:
    def __init__(self) -> None:
        self.by_id: dict[str, LibraryTrack] = {}

    def add(
        self,
        track_id: str,
        path: Path | None,
        title: str,
        *,
        readable: bool = True,
        duration_us: int = 212_000_000,
        genres: tuple[str, ...] = (),
    ) -> None:
        self.by_id[track_id] = LibraryTrack(
            track_id=track_id,
            path=path if path is not None else Path(""),
            title=title,
            artists=("MPH",),
            album="Album",
            duration_us=duration_us,
            readable=readable,
            genres=genres,
        )

    def track_ids(self) -> list[str]:
        return list(self.by_id)

    def tracks(self, track_ids: Sequence[str]) -> list[LibraryTrack]:
        return [self.by_id[track_id] for track_id in track_ids if track_id in self.by_id]


class FakePlaylists:
    def __init__(self) -> None:
        self.snapshots: dict[str, PlaylistSnapshot] = {}

    def set(self, playlist_id: str, name: str, track_ids: Sequence[str]) -> None:
        entries = tuple(
            PlaylistEntry(
                entry_id=f"{playlist_id}-{number}",
                track_id=track_id,
                title="",
                artist="",
                available=True,
            )
            for number, track_id in enumerate(track_ids)
        )
        self.snapshots[playlist_id] = PlaylistSnapshot(playlist_id, name, 1, entries)

    def read(self, playlist_id: str) -> PlaylistSnapshot | None:
        return self.snapshots.get(playlist_id)

    def name(self, playlist_id: str) -> str | None:
        snapshot = self.snapshots.get(playlist_id)
        return snapshot.name if snapshot is not None else None


class FakeFiles:
    """``recycle_file`` moves the file into the bin folder; it records each call and what it saw."""

    def __init__(self, bin_dir: Path, events: list[str]) -> None:
        self.bin_dir = bin_dir
        self.events = events
        self.calls: list[Path] = []
        self.temporaries_at_call: list[list[str]] = []
        self.failure: BaseException | None = None

    def recycle_file(self, path: Path) -> None:
        self.calls.append(path)
        self.events.append("recycle")
        self.temporaries_at_call.append(sorted(p.name for p in path.parent.glob("*.tmp.xml")))
        if self.failure is not None:
            raise self.failure
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        path.rename(self.bin_dir / f"{uuid.uuid4()}-{path.name}")


class FakeSettings:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.values.get(key, default)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def get_json(self, key: str, default: Any = None) -> Any:
        return default

    def set_json(self, key: str, value: Any) -> None:
        self.values[key] = str(value)

    def delete(self, key: str) -> None:
        self.values.pop(key, None)


class FakeJobs:
    def __init__(self) -> None:
        self.submitted: list[dict[str, Any]] = []

    def submit(
        self,
        task: Callable[[JobContext], None],
        *,
        label: str = "Background task",
        visible: bool = True,
        summary: Callable[[object], str] | None = None,
    ) -> JobId:
        self.submitted.append(
            {"task": task, "label": label, "visible": visible, "summary": summary}
        )
        return JobId(uuid.uuid4())

    def cancel(self, job_id: JobId) -> None:
        return None


class Harness:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.library = FakeLibrary()
        self.playlists = FakePlaylists()
        self.events: list[str] = []
        self.files = FakeFiles(base / "recycle-bin", self.events)
        self.settings = FakeSettings()
        self.jobs = FakeJobs()
        self.dialogs = MagicMock()
        self.notify = MagicMock()
        database = Database(base / "mtee.sqlite3")
        database.migrate()
        database.migrate_plugin(PLUGIN_ID, discover_migrations(MIGRATIONS))
        self.context = PluginContext(
            plugin_id=PLUGIN_ID,
            database=database,
            library=cast(LibraryAccess, self.library),
            playlists=cast(PlaylistAccess, self.playlists),
            jobs=cast(Any, self.jobs),
            files=cast(Any, self.files),
            settings=cast(Any, self.settings),
            base_dir=base / "plugin-data" / PLUGIN_ID,
            notify=self.notify,
            log=logging.getLogger("tests.rekordbox.export"),
            dialogs=cast(Any, self.dialogs),
        )

    def job(self) -> JobContext:
        return JobContext(JobId(uuid.uuid4()), MagicMock())

    def export(self, xml_path: Path) -> tuple[int, int]:
        return export.export_playlist(self.context, PLAYLIST, xml_path, self.job())


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path / "data")


@pytest.fixture
def xml_path(tmp_path: Path) -> Path:
    folder = tmp_path / "Rekordbox"
    folder.mkdir()
    return folder / "rekordbox.xml"


def _playlist_names(path: Path) -> list[str]:
    root = ET.parse(path).getroot()
    folder = root.find("PLAYLISTS/NODE/NODE")
    assert folder is not None
    return [node.get("Name", "") for node in folder.findall("NODE")]


def _locations(path: Path) -> list[str]:
    root = ET.parse(path).getroot()
    collection = root.find("COLLECTION")
    assert collection is not None
    return [track.get("Location", "") for track in collection.findall("TRACK")]


def _leftovers(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.glob("*.tmp.xml"))


def _export_to(harness: Harness, path: Path | None) -> None:
    """Run the menu action, then answer its save dialog with ``path`` (None: cancelled)."""
    export.run_export(harness.context, PLAYLIST)
    on_chosen = harness.dialogs.save_file.call_args.args[3]
    on_chosen(path)


def test_first_export_writes_the_file_and_records_the_node(
    harness: Harness, xml_path: Path, tmp_path: Path
) -> None:
    audio = tmp_path / "store" / "café one.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.playlists.set(PLAYLIST, "Warm-up", ["t1"])

    exported, skipped = harness.export(xml_path)

    assert (exported, skipped) == (1, 0)
    assert _playlist_names(xml_path) == ["Warm-up"]
    assert _locations(xml_path) == [location_of(str(audio))]
    assert harness.files.calls == []
    assert _leftovers(xml_path.parent) == []
    with harness.context.database.connection() as connection:
        row = connection.execute("SELECT node_name FROM rekordbox_export").fetchone()
    assert row["node_name"] == "Warm-up"


def test_write_sequence_is_temporary_then_recycle_then_rename(
    harness: Harness, xml_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.playlists.set(PLAYLIST, "Set", ["t1"])
    harness.export(xml_path)
    old_content = xml_path.read_bytes()
    real_replace = os.replace

    def spy_replace(source: Any, target: Any) -> None:
        harness.events.append(f"replace {Path(target).name}")
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", spy_replace)

    harness.export(xml_path)

    assert harness.events == ["recycle", "replace rekordbox.xml"]
    assert harness.files.calls == [xml_path]
    # When the old file went to the bin, the new one was already written under a temporary name.
    assert len(harness.files.temporaries_at_call[0]) == 1
    assert harness.files.temporaries_at_call[0][0].endswith(".tmp.xml")
    bin_files = list((harness.base / "recycle-bin").iterdir())
    assert [path.read_bytes() for path in bin_files] == [old_content]
    assert _leftovers(xml_path.parent) == []
    assert _playlist_names(xml_path) == ["Set"]


def test_a_failing_recycle_leaves_the_old_file_and_removes_the_temporary(
    harness: Harness, xml_path: Path, tmp_path: Path
) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.playlists.set(PLAYLIST, "Set", ["t1"])
    harness.export(xml_path)
    before = xml_path.read_bytes()
    harness.files.failure = OSError("The Recycle Bin is not available.")
    harness.playlists.set(PLAYLIST, "Set", ["t1"])

    with pytest.raises(export.ExportError) as raised:
        harness.export(xml_path)

    assert getattr(raised.value, "readable", False) is True
    assert "Recycle Bin" in str(raised.value)
    assert xml_path.read_bytes() == before
    assert _leftovers(xml_path.parent) == []


def test_a_failing_rename_after_recycle_says_where_the_old_file_went(
    harness: Harness, xml_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.playlists.set(PLAYLIST, "Set", ["t1"])
    harness.export(xml_path)

    def broken_replace(_source: Any, _target: Any) -> None:
        raise OSError("disk gone")

    monkeypatch.setattr(os, "replace", broken_replace)

    with pytest.raises(export.ExportError) as raised:
        harness.export(xml_path)

    assert "Recycle Bin" in str(raised.value)
    assert _leftovers(xml_path.parent) == []
    assert not xml_path.exists()


def test_unreadable_and_missing_entries_are_skipped_and_counted(
    harness: Harness, xml_path: Path, tmp_path: Path
) -> None:
    audio = tmp_path / "store" / "ok.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("ok", audio, "ok")
    harness.library.add("unreadable", tmp_path / "store" / "bad.mp3", "bad", readable=False)
    harness.library.add("no-path", None, "nothing")
    harness.playlists.set(PLAYLIST, "Mixed", ["ok", "unreadable", "gone", "", "no-path"])

    exported, skipped = harness.export(xml_path)

    assert (exported, skipped) == (1, 4)
    node = ET.parse(xml_path).getroot().find("PLAYLISTS/NODE/NODE/NODE")
    assert node is not None
    assert [key.get("Key") for key in node.findall("TRACK")] == ["1"]


def test_foreign_file_is_refused_and_untouched(harness: Harness, xml_path: Path) -> None:
    foreign = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<DJ_PLAYLISTS Version="1.0.0"><PRODUCT Name="rekordbox" Version="6.0.0"/>'
        b'<COLLECTION Entries="0"/><PLAYLISTS/></DJ_PLAYLISTS>'
    )
    xml_path.write_bytes(foreign)
    harness.playlists.set(PLAYLIST, "Set", [])

    with pytest.raises(ForeignXmlError):
        harness.export(xml_path)

    assert xml_path.read_bytes() == foreign
    assert harness.files.calls == []
    assert _leftovers(xml_path.parent) == []


def test_a_second_playlist_adds_its_node_and_a_rename_replaces_the_old_one(
    harness: Harness, xml_path: Path, tmp_path: Path
) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.playlists.set(PLAYLIST, "First", ["t1"])
    harness.export(xml_path)
    harness.playlists.set("playlist-2", "Second", ["t1"])
    export.export_playlist(harness.context, "playlist-2", xml_path, harness.job())
    assert _playlist_names(xml_path) == ["First", "Second"]

    harness.playlists.set(PLAYLIST, "Renamed", ["t1"])
    harness.export(xml_path)

    assert _playlist_names(xml_path) == ["Second", "Renamed"]
    with harness.context.database.connection() as connection:
        rows = connection.execute(
            "SELECT playlist_id, node_name FROM rekordbox_export ORDER BY playlist_id"
        ).fetchall()
    assert [(row["playlist_id"], row["node_name"]) for row in rows] == [
        (PLAYLIST, "Renamed"),
        ("playlist-2", "Second"),
    ]


def test_missing_playlist_is_a_readable_error(harness: Harness, xml_path: Path) -> None:
    with pytest.raises(export.ExportError, match="no longer exists"):
        harness.export(xml_path)

    assert not xml_path.exists()


def test_a_cancelled_job_writes_nothing(harness: Harness, xml_path: Path, tmp_path: Path) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.playlists.set(PLAYLIST, "Set", ["t1"])
    job = harness.job()
    job.request_cancel()

    with pytest.raises(JobCancelledError):
        export.export_playlist(harness.context, PLAYLIST, xml_path, job)

    assert not xml_path.exists()
    assert _leftovers(xml_path.parent) == []


def test_run_opens_the_save_dialog_named_after_the_playlist(harness: Harness) -> None:
    harness.playlists.set(PLAYLIST, "Warm-up", [])

    export.run_export(harness.context, PLAYLIST)

    harness.dialogs.save_file.assert_called_once()
    args = harness.dialogs.save_file.call_args.args
    assert args[:3] == ("Export to Rekordbox", "Warm-up.xml", ["Rekordbox XML (*.xml)"])
    assert callable(args[3])
    assert harness.dialogs.save_file.call_args.kwargs == {"folder": ""}
    assert harness.jobs.submitted == []


def test_run_starts_the_dialog_in_the_folder_of_the_last_export(
    harness: Harness, xml_path: Path
) -> None:
    harness.playlists.set(PLAYLIST, "Warm-up", [])
    harness.settings.set(export.LAST_FOLDER_SETTING, str(xml_path.parent))

    export.run_export(harness.context, PLAYLIST)

    assert harness.dialogs.save_file.call_args.kwargs == {"folder": str(xml_path.parent)}


def test_run_ignores_a_remembered_folder_that_is_gone(harness: Harness, tmp_path: Path) -> None:
    harness.playlists.set(PLAYLIST, "Warm-up", [])
    harness.settings.set(export.LAST_FOLDER_SETTING, str(tmp_path / "gone"))

    export.run_export(harness.context, PLAYLIST)

    assert harness.dialogs.save_file.call_args.kwargs == {"folder": ""}


def test_a_chosen_file_remembers_its_folder_and_submits_the_export_job(
    harness: Harness, xml_path: Path, tmp_path: Path
) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.library.add("bad", tmp_path / "store" / "b.mp3", "bad", readable=False)
    harness.playlists.set(PLAYLIST, "Warm-up", ["t1", "bad"])

    _export_to(harness, xml_path)

    assert harness.settings.get(export.LAST_FOLDER_SETTING) == str(xml_path.parent)
    assert len(harness.jobs.submitted) == 1
    submitted = harness.jobs.submitted[0]
    assert submitted["label"] == "Export to Rekordbox"
    assert submitted["visible"] is True
    job = harness.job()
    submitted["task"](job)
    assert xml_path.exists()
    summary = submitted["summary"]
    assert summary(object()) == ('Playlist "Warm-up" exported to Rekordbox (1 track, 1 skipped)')


def test_summary_without_an_outcome_says_not_exported(harness: Harness, xml_path: Path) -> None:
    harness.playlists.set(PLAYLIST, "Warm-up", [])
    _export_to(harness, xml_path)
    submitted = harness.jobs.submitted[0]

    assert submitted["summary"](object()) == 'Playlist "Warm-up" was not exported to Rekordbox.'


def test_a_foreign_file_is_announced_as_well_as_failing_the_job(
    harness: Harness, xml_path: Path
) -> None:
    xml_path.write_bytes(
        b'<DJ_PLAYLISTS Version="1.0.0"><PRODUCT Name="rekordbox"/></DJ_PLAYLISTS>'
    )
    harness.playlists.set(PLAYLIST, "Set", [])
    _export_to(harness, xml_path)

    job = harness.job()
    with pytest.raises(ForeignXmlError):
        harness.jobs.submitted[0]["task"](job)

    harness.notify.assert_called_once()
    assert "not made by MTEE" in harness.notify.call_args.args[0]


def test_export_target_has_the_rekordbox_label(harness: Harness) -> None:
    target = export.export_target(harness.context)

    assert isinstance(target, PlaylistExportTarget)
    assert (target.target_id, target.label) == ("rekordbox", "Rekordbox")


def test_a_cancelled_dialog_exports_nothing_and_remembers_nothing(harness: Harness) -> None:
    harness.playlists.set(PLAYLIST, "Warm-up", [])

    _export_to(harness, None)

    assert harness.jobs.submitted == []
    assert harness.settings.get(export.LAST_FOLDER_SETTING) is None
    harness.notify.assert_not_called()


def test_run_of_a_missing_playlist_says_so_and_opens_no_dialog(harness: Harness) -> None:
    export.run_export(harness.context, "no-such-playlist")

    harness.dialogs.save_file.assert_not_called()
    harness.notify.assert_called_once_with(
        "The playlist no longer exists, so nothing was exported."
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("Warm-up", "Warm-up", id="plain-name-unchanged"),
        pytest.param('a<b>c:d"e/f\\g|h?i*j', "a_b_c_d_e_f_g_h_i_j", id="invalid-characters"),
        pytest.param("tab\there\nline", "tab_here_line", id="control-characters"),
        pytest.param("Set. ", "Set", id="trailing-dots-and-spaces"),
        pytest.param("Mix...", "Mix", id="trailing-dots"),
        pytest.param("CON", "CON_", id="reserved-name"),
        pytest.param("com1", "com1_", id="reserved-name-any-case"),
        pytest.param("LPT9", "LPT9_", id="reserved-lpt"),
        pytest.param("CON.mix", "CON_.mix", id="reserved-name-before-a-dot"),
        pytest.param("CONSOLE", "CONSOLE", id="reserved-prefix-is-fine"),
        pytest.param("", "playlist", id="empty"),
        pytest.param(" . ", "playlist", id="only-dots-and-spaces"),
    ],
)
def test_safe_name_makes_a_windows_file_name(name: str, expected: str) -> None:
    assert export.safe_name(name) == expected


def test_genres_of_a_track_are_written_as_one_comma_separated_genre(
    harness: Harness, xml_path: Path, tmp_path: Path
) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one", genres=("Techno", "Dub"))
    harness.library.add("t2", tmp_path / "store" / "b.mp3", "two")
    (tmp_path / "store" / "b.mp3").write_bytes(b"audio")
    harness.playlists.set(PLAYLIST, "Set", ["t1", "t2"])

    harness.export(xml_path)

    tracks = ET.parse(xml_path).getroot().find("COLLECTION")
    assert tracks is not None
    genres = {track.get("Name"): track.get("Genre") for track in tracks.findall("TRACK")}
    assert genres == {"one": "Techno, Dub", "two": ""}


def test_two_playlists_exported_at_once_to_one_file_both_end_up_in_it(
    harness: Harness, xml_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    audio = tmp_path / "store" / "a.mp3"
    audio.parent.mkdir()
    audio.write_bytes(b"audio")
    harness.library.add("t1", audio, "one")
    harness.playlists.set(PLAYLIST, "First", ["t1"])
    harness.playlists.set("playlist-2", "Second", ["t1"])
    real_read = export._read_existing

    def slow_read(path: Path) -> bytes | None:
        # Widen the window between reading the file and writing it, so that without the lock
        # the second export would read the file before the first one has written it.
        data = real_read(path)
        time.sleep(0.05)
        return data

    monkeypatch.setattr(export, "_read_existing", slow_read)
    errors: list[BaseException] = []

    def run(playlist_id: str) -> None:
        try:
            export.export_playlist(harness.context, playlist_id, xml_path, harness.job())
        except BaseException as error:  # pragma: no cover - reported below
            errors.append(error)

    threads = [threading.Thread(target=run, args=(pid,)) for pid in (PLAYLIST, "playlist-2")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert errors == []
    assert sorted(_playlist_names(xml_path)) == ["First", "Second"]
    assert _leftovers(xml_path.parent) == []


def test_the_service_offers_the_export_target_dialog_and_settings_page(harness: Harness) -> None:
    from mtee.plugins.rekordbox import create  # pyright: ignore[reportMissingImports]

    kinds = {type(item).__name__ for item in create(harness.context).contributions()}

    assert {"PlaylistExportTarget", "PluginDialog", "SettingsPage"} <= kinds
