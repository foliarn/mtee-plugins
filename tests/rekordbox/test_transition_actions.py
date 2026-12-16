"""The plan 148 actions: saving (Ctrl+T and the entry menu), jumping, removing an entry.

A real ``Database`` in ``tmp_path`` with the core and plugin migrations; the library, player, files
and jobs are fakes. The fake jobs run each task at once and keep the summary and any readable error
the way the job service would. Cue sheets are written to ``tmp_path``; no audio is opened.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import QObject, QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine

from mtee.assets import qml_dir  # pyright: ignore[reportMissingImports]
from mtee.persistence.database import Database, discover_migrations  # pyright: ignore[reportMissingImports]
from mtee.plugins.api import (  # pyright: ignore[reportMissingImports]
    Chapter,
    ChapterAction,
    JobContext,
    JobId,
    LibraryAccess,
    LibraryRoot,
    LibraryTrack,
    PlayingTrack,
    PlaylistExportTarget,
    PluginContext,
    PluginDialog,
    SettingsPage,
    Shortcut,
    StartupTask,
    TrackChapters,
)
from mtee.plugins.rekordbox import index  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox import transition_actions as actions  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.cue import remove_track  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.export_ui import SettingsBackend  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.transitions import SAVED_GROUP_ID, TransitionStore  # pyright: ignore[reportMissingImports]

PLUGIN_ID = "rekordbox"
PLUGIN_ROOT = Path(__file__).resolve().parents[2] / "plugins" / "rekordbox"
MIGRATIONS = PLUGIN_ROOT / "migrations"
UI = PLUGIN_ROOT / "ui"


class FakeLibrary:
    def __init__(self) -> None:
        self.tracks_by_id: dict[str, LibraryTrack] = {}
        self.root_paths: list[Path] = []

    def add(self, track_id: str, path: Path, title: str, artists: Sequence[str] = ()) -> None:
        self.tracks_by_id[track_id] = LibraryTrack(
            track_id=track_id,
            path=path,
            title=title,
            artists=tuple(artists),
            album="",
            duration_us=0,
            readable=True,
        )

    def track_ids(self) -> list[str]:
        return list(self.tracks_by_id)

    def tracks(self, track_ids: Sequence[str]) -> list[LibraryTrack]:
        return [self.tracks_by_id[i] for i in track_ids if i in self.tracks_by_id]

    def roots(self) -> list[LibraryRoot]:
        return [LibraryRoot(root_id=str(p), path=p) for p in self.root_paths]


class FakePlayer:
    def __init__(self) -> None:
        self.playing: PlayingTrack | None = None
        self.known: set[str] = set()
        self.played: list[tuple[str, float]] = []

    def current(self) -> PlayingTrack | None:
        return self.playing

    def play_at(self, track_id: str, seconds: float) -> None:
        if track_id not in self.known:
            raise LookupError(track_id)
        self.played.append((track_id, seconds))


class FakeFiles:
    """Writes the new bytes in place of the old file, as the core does (the bin is not modelled)."""

    def __init__(self) -> None:
        self.replaced: list[tuple[Path, bytes]] = []

    def replace_sidecar(self, path: Path, data: bytes) -> Path:
        self.replaced.append((path, data))
        path.write_bytes(data)
        return path


class FakeSettings:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.values.get(key, default)

    def set(self, key: str, value: str) -> None:
        self.values[key] = value

    def delete(self, key: str) -> None:
        self.values.pop(key, None)

    def get_json(self, key: str, default: Any = None) -> Any:
        return default

    def set_json(self, key: str, value: Any) -> None:
        self.values[key] = json.dumps(value)


class FakeJobs:
    """Runs each submitted task at once. Readable errors and summaries are kept, as the job
    service keeps them for the Tasks window."""

    def __init__(self) -> None:
        self.submitted: list[tuple[str, bool]] = []
        self.errors: list[str] = []
        self.summaries: list[str] = []

    def submit(
        self,
        task: Callable[[JobContext], None],
        *,
        label: str = "Background task",
        visible: bool = True,
        summary: Callable[[object], str] | None = None,
    ) -> JobId:
        job_id = JobId(uuid.uuid4())
        self.submitted.append((label, visible))
        try:
            task(JobContext(job_id, MagicMock()))
        except actions.EditError as error:
            self.errors.append(str(error))
        if summary is not None:
            self.summaries.append(summary(None))
        return job_id

    def cancel(self, job_id: JobId) -> None:
        return None


class Harness:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.library = FakeLibrary()
        self.player = FakePlayer()
        self.files = FakeFiles()
        self.jobs = FakeJobs()
        self.settings = FakeSettings()
        self.notices: list[str] = []
        self.refreshes = 0
        self.dialogs: list[tuple[str, str]] = []
        database = Database(base / "mtee.sqlite3")
        database.migrate()
        database.migrate_plugin(PLUGIN_ID, discover_migrations(MIGRATIONS))
        self.context = PluginContext(
            plugin_id=PLUGIN_ID,
            database=database,
            library=cast(LibraryAccess, self.library),
            playlists=MagicMock(),
            jobs=cast(Any, self.jobs),
            files=cast(Any, self.files),
            settings=cast(Any, self.settings),
            base_dir=base / "plugin-data" / PLUGIN_ID,
            notify=self.notices.append,
            log=logging.getLogger("tests.rekordbox.transitions"),
            refresh_ui=self._refresh,
            open_dialog=lambda dialog_id, ref="": self.dialogs.append((dialog_id, ref)),
            player=cast(Any, self.player),
        )

    def _refresh(self) -> None:
        self.refreshes += 1

    def index(self) -> None:
        index.index_all(self.context, JobContext(JobId(uuid.uuid4()), MagicMock()))

    def store(self) -> TransitionStore:
        return TransitionStore(self.context)


def _write(path: Path, data: bytes = b"") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _cue(tracks: Sequence[tuple[str, str, str]]) -> bytes:
    """A Rekordbox-style sheet: ``tracks`` are (title, performer, INDEX 01 time)."""
    lines = [
        'REM RECORDED_BY "rekordbox-dj"',
        'PERFORMER "foliarn"',
        'FILE "01 FUN IMPRO.wav" WAVE',
    ]
    for number, (title, performer, start) in enumerate(tracks, start=1):
        lines.append(f"TRACK {number:02d} AUDIO")
        lines.append(f'TITLE "{title}"')
        if performer:
            lines.append(f'PERFORMER "{performer}"')
        lines.append(f"INDEX 01 {start}")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


FUN_TRACKS = [
    ("Intro", "", "00:00:00"),
    ("Pushing", "MPH", "00:09:04"),
    ("Last", "", "01:02:50"),
]


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path / "data")


@pytest.fixture
def recording(tmp_path: Path, harness: Harness) -> tuple[Path, Path]:
    """A recording "rec" with its cue, indexed; returns (cue path, audio path)."""
    music = tmp_path / "Music"
    folder = music / "FUN IMPRO"
    audio = _write(folder / "foliarn - 01 FUN IMPRO.wav")
    cue = _write(folder / "01 FUN IMPRO.cue", _cue(FUN_TRACKS))
    harness.library.add("rec", audio, "01 FUN IMPRO", ["foliarn"])
    harness.library.root_paths = [music]
    harness.index()
    return cue, audio


def _titles(harness: Harness, track_id: str = "rec") -> list[str]:
    return [chapter.title for chapter in index.chapters(harness.context, track_id)]


def _saved(harness: Harness) -> list[Any]:
    return harness.store().list_group(SAVED_GROUP_ID)


# ------------------------------------------------------------------ Ctrl+T (P2)


def test_ctrl_t_with_nothing_playing_says_so_and_saves_nothing(harness: Harness) -> None:
    harness.player.playing = None

    actions.TransitionActions(harness.context).save_at_player()

    assert harness.notices == ["Nothing is playing."]
    assert harness.jobs.submitted == []
    assert _saved(harness) == []


@pytest.mark.parametrize(
    ("position", "from_title", "to_title"),
    [
        pytest.param(300.0, "Intro", "Pushing", id="between-intro-and-pushing-nearer-pushing"),
        pytest.param(100.0, "", "Intro", id="first-entry-has-no-a"),
        pytest.param(4000.0, "Pushing", "Last", id="after-the-last-entry"),
        pytest.param(700.0, "Intro", "Pushing", id="just-after-pushing-starts"),
    ],
)
def test_ctrl_t_picks_the_entry_nearest_the_moment(
    recording: tuple[Path, Path], harness: Harness, position: float, from_title: str, to_title: str
) -> None:
    harness.player.playing = PlayingTrack("rec", position, True)

    actions.TransitionActions(harness.context).save_at_player()

    saved = _saved(harness)
    assert len(saved) == 1
    assert (saved[0].track_id, saved[0].position_seconds) == ("rec", position)
    assert (saved[0].from_title, saved[0].to_title) == (from_title, to_title)
    assert harness.refreshes == 1


def test_ctrl_t_on_a_track_without_tracklist_saves_nothing_and_says_so(
    tmp_path: Path, harness: Harness
) -> None:
    harness.library.add("plain", _write(tmp_path / "plain.wav"), "Plain")
    harness.player.playing = PlayingTrack("plain", 760.0, True)

    actions.TransitionActions(harness.context).save_at_player()

    assert _saved(harness) == []
    assert harness.jobs.submitted == []
    assert harness.refreshes == 0
    assert harness.notices == ["Ctrl+T saves transitions in recordings with a tracklist (.cue)."]


def test_the_entry_menu_still_saves_in_a_recording_with_a_tracklist(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    chapter = index.chapters(harness.context, "rec")[1]

    actions.TransitionActions(harness.context).save_at_entry("rec", 1, chapter)

    assert len(_saved(harness)) == 1


def test_ctrl_t_notice_names_the_pair(recording: tuple[Path, Path], harness: Harness) -> None:
    harness.player.playing = PlayingTrack("rec", 300.0, True)

    actions.TransitionActions(harness.context).save_at_player()

    assert harness.notices == ["Transition saved at 5:00 (Intro → Pushing)"]


def test_ctrl_t_notice_shows_a_missing_side_as_an_ellipsis(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    harness.player.playing = PlayingTrack("rec", 100.0, True)

    actions.TransitionActions(harness.context).save_at_player()

    assert harness.notices == ["Transition saved at 1:40 (… → Intro)"]


def test_saving_runs_hidden_so_no_task_row_is_shown(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    harness.player.playing = PlayingTrack("rec", 300.0, True)

    actions.TransitionActions(harness.context).save_at_player()

    assert harness.jobs.submitted == [("Save transition", False)]


# ------------------------------------------------------------------ entry menu save (P2)


def test_save_transition_on_an_entry_uses_its_start_and_the_entry_before(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    pushing = index.chapters(harness.context, "rec")[1]

    actions.TransitionActions(harness.context).save_at_entry("rec", 1, pushing)

    saved = _saved(harness)
    assert saved[0].position_seconds == pytest.approx(544.0)
    assert (saved[0].from_title, saved[0].to_title) == ("Intro", "Pushing")
    assert saved[0].to_artist == "MPH"
    assert harness.notices == ["Transition saved at 9:04 (Intro → Pushing)"]


def test_save_transition_on_the_first_entry_has_no_a(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    intro = index.chapters(harness.context, "rec")[0]

    actions.TransitionActions(harness.context).save_at_entry("rec", 0, intro)

    saved = _saved(harness)
    assert (saved[0].from_title, saved[0].to_title) == ("", "Intro")


def test_entry_pair_for_an_entry_no_longer_listed_uses_the_entry_itself() -> None:
    gone = Chapter(start_seconds=9.0, title="Gone", ref="9")
    listed = [Chapter(start_seconds=0.0, title="A", ref="1")]

    assert actions.entry_pair(listed, gone) == (None, gone)


def test_nearest_pair_without_tracklist_is_empty() -> None:
    assert actions.nearest_pair([], 12.0) == (None, None)


def test_format_time_is_m_ss_below_an_hour_and_h_mm_ss_from_it() -> None:
    assert actions.format_time(760.9) == "12:40"
    assert actions.format_time(3600.0) == "1:00:00"
    assert actions.format_time(3770.0) == "1:02:50"


# ------------------------------------------------------------------ jump (P3)


def _transition_at(harness: Harness, position: float, track_id: str = "rec") -> str:
    return harness.store().save(track_id, position, "", "", "", "")


def test_jump_starts_ten_seconds_before_by_default(harness: Harness) -> None:
    harness.player.known = {"rec"}
    transition = _transition_at(harness, 100.0)

    actions.TransitionActions(harness.context).jump(transition)

    assert harness.player.played == [("rec", 90.0)]


def test_jump_uses_the_preroll_setting(harness: Harness) -> None:
    harness.player.known = {"rec"}
    harness.settings.set(actions.PREROLL_SETTING, "30")
    transition = _transition_at(harness, 100.0)

    actions.TransitionActions(harness.context).jump(transition)

    assert harness.player.played == [("rec", 70.0)]


def test_jump_clamps_at_zero(harness: Harness) -> None:
    harness.player.known = {"rec"}
    transition = _transition_at(harness, 5.0)

    actions.TransitionActions(harness.context).jump(transition)

    assert harness.player.played == [("rec", 0.0)]


def test_jump_to_a_track_no_longer_in_the_library_notifies(harness: Harness) -> None:
    transition = _transition_at(harness, 100.0, track_id="gone")

    actions.TransitionActions(harness.context).jump(transition)

    assert harness.player.played == []
    assert harness.notices == ["The recording of this transition is no longer in the library."]


def test_jump_to_a_missing_transition_notifies(harness: Harness) -> None:
    actions.TransitionActions(harness.context).jump("no-such-transition")

    assert harness.player.played == []
    assert harness.notices == ["This transition no longer exists."]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, 10), ("abc", 10), ("-4", 0), ("500", 120), ("42", 42)],
)
def test_preroll_setting_is_read_clamped_and_defaulted(
    harness: Harness, raw: str | None, expected: int
) -> None:
    if raw is not None:
        harness.settings.set(actions.PREROLL_SETTING, raw)

    assert actions.preroll_seconds(harness.context) == expected


def test_store_preroll_clamps_before_saving(harness: Harness) -> None:
    actions.store_preroll(harness.context, 200)

    assert harness.settings.get(actions.PREROLL_SETTING) == "120"


# ------------------------------------------------------------------ remove from tracklist (P6)


def test_remove_entry_opens_the_confirmation_with_the_entry_ref(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    pushing = index.chapters(harness.context, "rec")[1]

    actions.TransitionActions(harness.context).remove_entry("rec", 1, pushing)

    assert len(harness.dialogs) == 1
    dialog_id, ref = harness.dialogs[0]
    assert dialog_id == actions.REMOVE_DIALOG_ID
    assert json.loads(ref) == {
        "track_id": "rec",
        "ref": "2",
        "title": "Pushing",
        "cue": "01 FUN IMPRO.cue",
    }
    assert harness.files.replaced == []


def test_remove_entry_rewrites_the_cue_and_the_tracklist_loses_one_entry(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    cue, _ = recording
    original = cue.read_bytes()
    pushing = index.chapters(harness.context, "rec")[1]
    chapter_actions = actions.TransitionActions(harness.context)
    chapter_actions.remove_entry("rec", 1, pushing)
    _, ref = harness.dialogs[0]

    chapter_actions.confirm_remove(ref)

    assert harness.files.replaced == [(cue, remove_track(original, 2))]
    assert cue.read_bytes() == remove_track(original, 2)
    assert _titles(harness) == ["Intro", "Last"]
    assert harness.jobs.submitted == [("Edit tracklist", True)]
    assert harness.jobs.summaries == ['Removed "Pushing" from the tracklist']
    assert harness.jobs.errors == []
    assert harness.refreshes == 1


def test_remove_entry_keeps_the_other_lines_of_the_cue(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    cue, _ = recording
    before = cue.read_text(encoding="utf-8").splitlines()
    pushing = index.chapters(harness.context, "rec")[1]
    chapter_actions = actions.TransitionActions(harness.context)
    chapter_actions.remove_entry("rec", 1, pushing)

    chapter_actions.confirm_remove(harness.dialogs[0][1])

    after = cue.read_text(encoding="utf-8").splitlines()
    assert after[:3] == before[:3]
    assert 'TITLE "Last"' in after
    assert "TRACK 02 AUDIO" in after
    assert "TRACK 03 AUDIO" not in after
    assert 'TITLE "Pushing"' not in after


def test_a_cue_that_changed_since_is_read_again_and_nothing_is_written(
    recording: tuple[Path, Path], harness: Harness
) -> None:
    cue, _ = recording
    pushing = index.chapters(harness.context, "rec")[1]
    chapter_actions = actions.TransitionActions(harness.context)
    chapter_actions.remove_entry("rec", 1, pushing)
    _, ref = harness.dialogs[0]
    # Another program renames the second track after the tracklist was shown.
    cue.write_bytes(cue.read_bytes().replace(b'TITLE "Pushing"', b'TITLE "Renamed"'))

    chapter_actions.confirm_remove(ref)

    assert harness.files.replaced == []
    assert len(harness.jobs.errors) == 1
    assert "changed since the tracklist was shown" in harness.jobs.errors[0]
    assert "Try again." in harness.jobs.errors[0]
    assert harness.jobs.summaries == ['"Pushing" was not removed from the tracklist.']
    assert _titles(harness) == ["Intro", "Renamed", "Last"]


def test_an_unreadable_request_notifies_and_starts_no_job(harness: Harness) -> None:
    actions.TransitionActions(harness.context).confirm_remove("not json")

    assert harness.jobs.submitted == []
    assert harness.notices == ["The entry could not be removed: the request is not readable."]


def test_removing_the_only_track_is_a_readable_failure(tmp_path: Path, harness: Harness) -> None:
    music = tmp_path / "Music"
    folder = music / "ONE"
    audio = _write(folder / "one.wav")
    cue = _write(folder / "one.cue", _cue([("Only", "", "00:00:00")]))
    harness.library.add("one", audio, "one")
    harness.library.root_paths = [music]
    harness.index()
    only = index.chapters(harness.context, "one")[0]
    chapter_actions = actions.TransitionActions(harness.context)
    chapter_actions.remove_entry("one", 0, only)

    chapter_actions.confirm_remove(harness.dialogs[0][1])

    assert harness.files.replaced == []
    assert cue.exists()
    assert len(harness.jobs.errors) == 1
    assert "cannot be changed" in harness.jobs.errors[0]


def test_entry_removal_is_not_offered_without_a_ref(harness: Harness) -> None:
    contributions = actions.TransitionActions(harness.context).contributions()
    remove = next(
        item
        for item in contributions
        if isinstance(item, ChapterAction) and item.action_id == "remove_entry"
    )
    assert remove.enabled is not None
    assert remove.enabled("rec", Chapter(start_seconds=0.0, title="A", ref="")) is False
    assert remove.enabled("rec", Chapter(start_seconds=0.0, title="A", ref="1")) is True


# ------------------------------------------------------------------ contributions


def test_the_plugin_declares_ctrl_t_and_the_two_entry_actions(tmp_path: Path) -> None:
    contributions = actions.TransitionActions(_bare_context(tmp_path)).contributions()

    shortcuts = [item for item in contributions if isinstance(item, Shortcut)]
    assert [(item.shortcut_id, item.sequence, item.label) for item in shortcuts] == [
        ("save_transition", "Ctrl+T", "Save transition")
    ]
    entry_actions = [item for item in contributions if isinstance(item, ChapterAction)]
    assert [(item.action_id, item.label) for item in entry_actions] == [
        ("save_transition", "Save transition"),
        ("remove_entry", "Remove from tracklist"),
    ]
    dialogs = [item for item in contributions if isinstance(item, PluginDialog)]
    assert [item.dialog_id for item in dialogs] == ["remove_entry"]


def test_the_service_keeps_every_existing_contribution(tmp_path: Path) -> None:
    from mtee.plugins.rekordbox import create  # pyright: ignore[reportMissingImports]

    kinds = [type(item) for item in create(_bare_context(tmp_path)).contributions()]

    for expected in (
        TrackChapters,
        StartupTask,
        PlaylistExportTarget,
        SettingsPage,
        Shortcut,
        ChapterAction,
        PluginDialog,
    ):
        assert expected in kinds
    assert kinds.count(ChapterAction) == 2
    # The remove dialog (plan 148) and the three group dialogs of the Transitions pane; the export
    # dialog is gone (plan 149). The pane adds its activity, section, tab kind and two tab actions.
    assert kinds.count(PluginDialog) == 4
    assert len(kinds) == 17
    assert kinds.count(StartupTask) == 1


def _bare_context(base: Path) -> PluginContext:
    """A context with a real database and nothing else in use: for the declared contributions."""
    database = Database(base / "mtee.sqlite3")
    database.migrate()
    database.migrate_plugin(PLUGIN_ID, discover_migrations(MIGRATIONS))
    return PluginContext(
        plugin_id=PLUGIN_ID,
        database=database,
        library=cast(LibraryAccess, FakeLibrary()),
        playlists=MagicMock(),
        jobs=MagicMock(),
        files=MagicMock(),
        settings=cast(Any, FakeSettings()),
        base_dir=base / "plugin-data" / PLUGIN_ID,
        notify=lambda text: None,
        log=logging.getLogger("tests.rekordbox.transitions"),
    )


# ------------------------------------------------------------------ QML


# The engine and the component must outlive the item they create: the item is kept by its engine.
_KEPT: list[object] = []


def _load(name: str, initial: dict[str, object]) -> QObject:
    engine = QQmlEngine()
    engine.addImportPath(str(qml_dir()))
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(UI / name)))
    _KEPT.extend([engine, component])
    created = component.createWithInitialProperties(initial)
    assert created is not None, [error.toString() for error in component.errors()]
    return created


def test_remove_dialog_shows_the_entry_title_and_the_cue_name(qapp: object) -> None:
    ref = json.dumps({"track_id": "rec", "ref": "2", "title": "Pushing", "cue": "a.cue"})
    created = _load("remove_entry.qml", {"ref": ref})

    text = created.findChild(QObject, "rekordboxRemoveText")
    assert text is not None
    assert text.property("text") == (
        'Remove "Pushing" from the tracklist? MTEE rewrites a.cue; the previous version goes to '
        "the Recycle Bin."
    )


def test_settings_page_shows_the_preroll(qapp: object, harness: Harness) -> None:
    harness.settings.set(actions.PREROLL_SETTING, "30")
    backend = SettingsBackend(harness.context)
    created = _load("settings.qml", {"backend": backend})

    row = created.findChild(QObject, "rekordboxPreroll")
    assert row is not None
    assert row.property("value") == 30


def test_settings_page_has_no_export_file_row(qapp: object, harness: Harness) -> None:
    created = _load("settings.qml", {"backend": SettingsBackend(harness.context)})

    assert created.findChild(QObject, "rekordboxXmlPath") is None
    assert created.findChild(QObject, "rekordboxPreroll") is not None


def test_a_new_install_starts_with_a_ten_second_preroll(qapp: object, harness: Harness) -> None:
    created = _load("settings.qml", {"backend": SettingsBackend(harness.context)})

    row = created.findChild(QObject, "rekordboxPreroll")
    assert row is not None
    assert row.property("value") == 10
    assert actions.DEFAULT_PREROLL == 10
