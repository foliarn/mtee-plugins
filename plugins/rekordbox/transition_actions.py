"""The actions of plan 148: save a transition (P2), jump to one (P3), remove an entry (P6).

Everything the graphical thread does here is a read of the player or of the plugin's own tables,
or a submit to ``context.jobs``. The cue rewrite and the database writes run in jobs, and so does
reading the tracklist, which may touch disk.

The removal writes the cue through ``context.files.replace_sidecar`` (the old file goes to the
Recycle Bin) and then indexes the track again. The Qt backend of the confirmation dialog is
``EntryBackend``; the Settings page reads and sets the jump preroll through ``export_ui``.
Ctrl+T saves only in a recording with a tracklist (plan 149).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Slot

from mtee.plugins.api import (  # pyright: ignore[reportMissingImports]
    Chapter,
    ChapterAction,
    Contribution,
    JobContext,
    PluginContext,
    PluginDialog,
    Shortcut,
)

from . import index
from .cue import CueError, parse_cue, remove_track
from .transitions import TransitionStore

SHORTCUT_ID = "save_transition"
SHORTCUT_SEQUENCE = "Ctrl+T"
SHORTCUT_LABEL = "Save transition"
ENTRY_SAVE_ID = "save_transition"
ENTRY_SAVE_LABEL = "Save transition"
ENTRY_REMOVE_ID = "remove_entry"
ENTRY_REMOVE_LABEL = "Remove from tracklist"
REMOVE_DIALOG_ID = "remove_entry"
REMOVE_QML = Path(__file__).resolve().parent / "ui" / "remove_entry.qml"
PREROLL_SETTING = "preroll_seconds"
DEFAULT_PREROLL = 10
MAX_PREROLL = 120
EDIT_LABEL = "Edit tracklist"
MISSING_RECORDING = "The recording of this transition is no longer in the library."
MISSING_TRANSITION = "This transition no longer exists."
NO_TRACKLIST = "Ctrl+T saves transitions in recordings with a tracklist (.cue)."

Pick = Callable[[list[Chapter]], tuple[Chapter | None, Chapter | None]]


class EditError(RuntimeError):
    """A readable failure of a tracklist edit: the sentence is what the Tasks window shows."""

    readable = True


# ------------------------------------------------------------------ pure choices of A and B


def nearest_pair(
    tracklist: Sequence[Chapter], position: float
) -> tuple[Chapter | None, Chapter | None]:
    """(A, B) for a moment: B is the entry whose start is nearest to ``position`` (the earlier
    one on a tie) and A the entry before B. Both None without a tracklist; A None for the first
    entry."""
    if not tracklist:
        return None, None
    best = min(
        range(len(tracklist)),
        key=lambda index: (abs(tracklist[index].start_seconds - position), index),
    )
    before = tracklist[best - 1] if best > 0 else None
    return before, tracklist[best]


def entry_pair(
    tracklist: Sequence[Chapter], chapter: Chapter
) -> tuple[Chapter | None, Chapter | None]:
    """(A, B) for an entry: B is the entry matching ``chapter`` (by ``ref``, or by start when it has
    none) and A the entry before it in the list. When the entry is no longer listed, B is
    ``chapter`` itself and A is None."""
    for position, item in enumerate(tracklist):
        same = (
            item.ref == chapter.ref
            if chapter.ref
            else abs(item.start_seconds - chapter.start_seconds) < 0.001
        )
        if same:
            return (tracklist[position - 1] if position > 0 else None), item
    return None, chapter


def format_time(seconds: float) -> str:
    """``m:ss`` below an hour, ``h:mm:ss`` from it; the fraction of a second is dropped."""
    total = max(0, int(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def saved_message(position: float, before: Chapter | None, after: Chapter | None) -> str:
    """ "Transition saved at 12:40 (A → B)"; without A and B names, the time alone."""
    text = f"Transition saved at {format_time(position)}"
    left = before.title if before is not None else ""
    right = after.title if after is not None else ""
    if not left and not right:
        return text
    return f"{text} ({left or '…'} → {right or '…'})"


def preroll_seconds(context: PluginContext) -> int:
    """The jump preroll from the settings: 10 by default, clamped to 0 to 120."""
    raw = context.settings.get(PREROLL_SETTING, None)
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_PREROLL
    return min(max(value, 0), MAX_PREROLL)


def store_preroll(context: PluginContext, value: int) -> None:
    """Keep the jump preroll, clamped to 0 to 120 seconds."""
    context.settings.set(PREROLL_SETTING, str(min(max(int(value), 0), MAX_PREROLL)))


# ------------------------------------------------------------------ the actions


class TransitionActions:
    """The graphical-thread entry points of the plan 148 actions, and their contributions."""

    def __init__(self, context: PluginContext, on_change: Callable[[], None] | None = None) -> None:
        self._context = context
        # Called after a saved transition (job thread): the Transitions pane shows it at once.
        self._changed: Callable[[], None] = on_change or context.refresh_ui
        self._entry_backend = EntryBackend(self)

    def contributions(self) -> list[Contribution]:
        return [
            Shortcut(SHORTCUT_ID, SHORTCUT_SEQUENCE, SHORTCUT_LABEL, self.save_at_player),
            ChapterAction(
                ENTRY_SAVE_ID,
                ENTRY_SAVE_LABEL,
                self.save_at_entry,
            ),
            ChapterAction(
                ENTRY_REMOVE_ID,
                ENTRY_REMOVE_LABEL,
                self.remove_entry,
                enabled=lambda _track_id, chapter: bool(chapter.ref),
            ),
            PluginDialog(REMOVE_DIALOG_ID, REMOVE_QML, backend=self._entry_backend, width=440),
        ]

    # --- P2: saving

    def save_at_player(self) -> None:
        """Ctrl+T (graphical thread): save the moment being played."""
        playing = self._context.player.current()
        if playing is None:
            self._context.notify("Nothing is playing.")
            return
        if playing.track_id not in index.has_chapters(self._context, [playing.track_id]):
            self._context.notify(NO_TRACKLIST)
            return
        position = playing.position_seconds
        self._submit_save(
            playing.track_id, position, lambda tracklist: nearest_pair(tracklist, position)
        )

    def save_at_entry(self, track_id: str, _chapter_index: int, chapter: Chapter) -> None:
        """The entry's menu (graphical thread): save the moment the entry comes in."""
        self._submit_save(
            track_id, chapter.start_seconds, lambda tracklist: entry_pair(tracklist, chapter)
        )

    def _submit_save(self, track_id: str, position: float, pick: Pick) -> None:
        context = self._context

        def task(_job: JobContext) -> None:
            tracklist = index.chapters(context, track_id)
            before, after = pick(tracklist)
            TransitionStore(context).save(
                track_id,
                position,
                before.title if before is not None else "",
                before.artist if before is not None else "",
                after.title if after is not None else "",
                after.artist if after is not None else "",
            )
            context.notify(saved_message(position, before, after))
            self._changed()

        context.jobs.submit(task, label=ENTRY_SAVE_LABEL, visible=False)

    # --- P3: jumping

    def jump(self, transition_id: str) -> None:
        """Play the transition's recording from its moment less the preroll (graphical thread)."""
        transition = TransitionStore(self._context).get(transition_id)
        if transition is None:
            self._context.notify(MISSING_TRANSITION)
            return
        start = max(0.0, transition.position_seconds - preroll_seconds(self._context))
        try:
            self._context.player.play_at(transition.track_id, start)
        except LookupError:
            self._context.notify(MISSING_RECORDING)

    # --- P6: removing an entry

    def remove_entry(self, track_id: str, _chapter_index: int, chapter: Chapter) -> None:
        """Ask for confirmation first (graphical thread); the job starts from the dialog."""
        row = _cue_row(self._context, track_id)
        if row is None:
            self._context.notify("This recording has no tracklist any more.")
            return
        ref = json.dumps(
            {
                "track_id": track_id,
                "ref": chapter.ref,
                "title": chapter.title,
                "cue": Path(str(row["cue_path"])).name,
            },
            ensure_ascii=False,
        )
        self._context.open_dialog(REMOVE_DIALOG_ID, ref)

    def confirm_remove(self, ref: str) -> None:
        """The dialog's Remove button (graphical thread): submit the cue rewrite as a job."""
        try:
            data: Any = json.loads(ref)
            track_id = str(data["track_id"])
            entry_ref = str(data["ref"])
            title = str(data["title"])
        except (ValueError, TypeError, KeyError):
            self._context.notify("The entry could not be removed: the request is not readable.")
            return
        context = self._context
        outcome: list[bool] = []

        def task(job: JobContext) -> None:
            try:
                remove_entry_from_cue(context, track_id, entry_ref, title, job)
            finally:
                context.refresh_ui()
            outcome.append(True)

        def summary(_status: object) -> str:
            if outcome:
                return f'Removed "{title}" from the tracklist'
            return f'"{title}" was not removed from the tracklist.'

        context.jobs.submit(task, label=EDIT_LABEL, visible=True, summary=summary)


def remove_entry_from_cue(
    context: PluginContext, track_id: str, ref: str, title: str, job: JobContext
) -> None:
    """Rewrite the cue of ``track_id`` without TRACK ``ref`` and index it again (job thread).

    The entry must still be that TRACK with the same title; otherwise the sheet changed since the
    tracklist was shown: it is read again and the user is asked to try again. Raises ``EditError``
    with a sentence for every readable failure; the old cue stays in place for each of them.
    """
    row = _cue_row(context, track_id)
    if row is None:
        raise EditError("This recording has no tracklist any more, so nothing was removed.")
    cue = Path(str(row["cue_path"]))
    try:
        data = cue.read_bytes()
    except OSError as error:
        raise EditError(
            f'"{cue.name}" could not be read, so nothing was removed: {error}'
        ) from error
    try:
        sheet = parse_cue(data)
        number = int(ref)
    except (CueError, ValueError) as error:
        raise EditError(f'"{cue.name}" cannot be changed: {error}') from error

    current = next((track for track in sheet.tracks if track.number == number), None)
    if current is None or (current.title.strip() or f"Track {number:02d}") != title:
        index.reindex_track(context, track_id)
        raise EditError(
            f'"{cue.name}" changed since the tracklist was shown, so MTEE read it again. Try again.'
        )
    job.raise_if_cancelled()
    try:
        new_data = remove_track(data, number)
    except CueError as error:
        raise EditError(f'"{cue.name}" cannot be changed: {error}') from error
    job.raise_if_cancelled()
    try:
        context.files.replace_sidecar(cue, new_data)
    except (OSError, ValueError) as error:
        raise EditError(f'"{cue.name}" could not be replaced: {error}') from error
    index.reindex_track(context, track_id)


def _cue_row(context: PluginContext, track_id: str) -> Any:
    return (
        context.database.connection()
        .execute(f"SELECT cue_path FROM {index.TABLE} WHERE track_id = ?", (track_id,))
        .fetchone()
    )


class EntryBackend(QObject):
    """The Qt side of the confirmation dialog: its Remove button hands the ref back to Python."""

    def __init__(self, actions: TransitionActions) -> None:
        super().__init__()
        self._actions = actions

    @Slot(str)
    def confirm(self, ref: str) -> None:
        """Remove the entry named by ``ref`` (the JSON the dialog was opened with)."""
        self._actions.confirm_remove(ref)
