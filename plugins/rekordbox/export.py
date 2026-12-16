"""Export of one local playlist to rekordbox.xml, and the menu target that starts it (plan 147, B5).

The write follows AGENTS.md section 4: the new file is written beside the old one under a new
name, the old file goes to the Recycle Bin through the core, and only then the new file takes the
name. Nothing is deleted for good; a failure leaves the old file where it is and removes the temp.
"""

from __future__ import annotations

import os
import threading
import uuid
from pathlib import Path

from mtee.plugins.api import (
    JobContext,
    PlaylistExportTarget,
    PluginContext,
)

from .manifest import MANIFEST
from .xml_export import ExportTrack, ForeignXmlError, build_document

TARGET_ID = "rekordbox"
TARGET_LABEL = "Rekordbox"
SAVE_TITLE = "Export to Rekordbox"
NAME_FILTERS = ["Rekordbox XML (*.xml)"]
# The folder of the last export: the save dialog opens there (the user chooses it every time).
LAST_FOLDER_SETTING = "last_export_folder"
INVALID_CHARACTERS = '<>:"/\\|?*'
RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{number}" for number in range(1, 10)}
    | {f"LPT{number}" for number in range(1, 10)}
)
TABLE = "rekordbox_export"
MAX_XML_BYTES = 50 * 1024 * 1024
# Two exports may target the same file (two playlists, two jobs): each read-build-write of the file
# runs under this lock, so the second one reads what the first one wrote and nothing is lost.
_EXPORT_LOCK = threading.Lock()


class ExportError(RuntimeError):
    """A readable failure of the export: the sentence is what the Tasks window shows."""

    readable = True


def export_playlist(
    context: PluginContext, playlist_id: str, xml_path: Path, job: JobContext
) -> tuple[int, int]:
    """Write the playlist into ``xml_path``; return ``(exported, skipped)`` entry counts.

    An entry is skipped when it is unresolved, its track is not in the library, or the track has no
    readable file. The old file is sent to the Recycle Bin; the new one is written under a temporary
    name first and then takes ``xml_path``. Raises ``ForeignXmlError`` for a file that is not
    MTEE's,
    ``ExportError`` for the other readable failures, and ``OSError`` when a write fails.
    """
    with _EXPORT_LOCK:
        return _export_locked(context, playlist_id, xml_path, job)


def _export_locked(
    context: PluginContext, playlist_id: str, xml_path: Path, job: JobContext
) -> tuple[int, int]:
    snapshot = context.playlists.read(playlist_id)
    if snapshot is None:
        raise ExportError("The playlist no longer exists, so nothing was exported.")

    ids = list(dict.fromkeys(entry.track_id for entry in snapshot.entries if entry.track_id))
    library = {track.track_id: track for track in context.library.tracks(ids)}
    tracks: list[ExportTrack] = []
    skipped = 0
    for entry in snapshot.entries:
        track = library.get(entry.track_id) if entry.track_id else None
        if track is None or not track.readable or not track.path.name:
            skipped += 1
            continue
        tracks.append(
            ExportTrack(
                path=str(track.path),
                title=track.title,
                artist=", ".join(track.artists),
                album=track.album,
                genre=", ".join(track.genres),
                duration_seconds=int(track.duration_us // 1_000_000),
            )
        )

    job.raise_if_cancelled()
    existing = _read_existing(xml_path)
    previous = _previous_node_name(context, playlist_id)
    try:
        data = build_document(
            existing, playlist_id, snapshot.name, tracks, previous, MANIFEST.version
        )
    except ForeignXmlError as error:
        raise ForeignXmlError(
            f'"{xml_path.name}" was not made by MTEE, so MTEE will not change it. '
            "Export to another file instead."
        ) from error

    temporary = xml_path.with_name(f"{xml_path.stem}.mtee-{uuid.uuid4()}.tmp.xml")
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
        job.raise_if_cancelled()
        if xml_path.exists():
            try:
                context.files.recycle_file(xml_path)
            except (OSError, ValueError) as error:
                raise ExportError(
                    f'The previous "{xml_path.name}" could not be sent to the Recycle Bin, so it '
                    f"was left in place and nothing was written: {error}"
                ) from error
        try:
            os.replace(temporary, xml_path)
        except OSError as error:
            raise ExportError(
                f'The new "{xml_path.name}" could not be put in place. The previous file is in '
                "the Recycle Bin and can be restored from there."
            ) from error
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise

    with context.database.transaction() as connection:
        connection.execute(
            f"INSERT OR REPLACE INTO {TABLE} (playlist_id, node_name) VALUES (?, ?)",
            (playlist_id, snapshot.name),
        )
    return len(tracks), skipped


def run_export(context: PluginContext, playlist_id: str) -> None:
    """The menu action, on the graphical thread: ask for the file each time, then export to it.

    The save dialog is named after the playlist and opens in the folder of the last export. A
    cancelled dialog changes nothing.
    """
    name = context.playlists.name(playlist_id)
    if name is None:
        context.notify("The playlist no longer exists, so nothing was exported.")
        return
    remembered = (context.settings.get(LAST_FOLDER_SETTING, "") or "").strip()
    folder = remembered if remembered and Path(remembered).is_dir() else ""

    def chosen(path: Path | None) -> None:
        if path is None:
            return
        context.settings.set(LAST_FOLDER_SETTING, str(path.parent))
        start_export(context, playlist_id, path)

    context.dialogs.save_file(
        SAVE_TITLE, f"{safe_name(name)}.xml", NAME_FILTERS, chosen, folder=folder
    )


def safe_name(name: str) -> str:
    """A playlist name as a Windows file name without its extension.

    Characters that Windows does not allow and control characters become ``_``; trailing dots and
    spaces are dropped; a reserved device name (CON, COM1, ...) gets ``_`` after it; an empty name
    becomes ``playlist``.
    """
    cleaned = "".join(
        "_" if character in INVALID_CHARACTERS or ord(character) < 32 else character
        for character in name
    ).rstrip(". ")
    stem, dot, rest = cleaned.partition(".")
    if stem.upper() in RESERVED_NAMES:
        stem += "_"
    return stem + dot + rest or "playlist"


def start_export(context: PluginContext, playlist_id: str, xml_path: Path) -> None:
    """Submit the export of ``playlist_id`` to ``xml_path`` as a visible job (graphical thread)."""
    name = context.playlists.name(playlist_id)
    if name is None:
        context.notify("The playlist no longer exists, so nothing was exported.")
        return
    outcome: list[tuple[int, int]] = []

    def task(job: JobContext) -> None:
        try:
            outcome.append(export_playlist(context, playlist_id, xml_path, job))
        except ForeignXmlError as error:
            context.notify(str(error))
            raise

    def summary(_status: object) -> str:
        if not outcome:
            return f'Playlist "{name}" was not exported to Rekordbox.'
        exported, skipped = outcome[0]
        return (
            f'Playlist "{name}" exported to Rekordbox '
            f"({_count(exported, 'track', 'tracks')}, {skipped} skipped)"
        )

    context.jobs.submit(task, label="Export to Rekordbox", visible=True, summary=summary)


def export_target(context: PluginContext) -> PlaylistExportTarget:
    """The "Export playlist to" entry of the playlist menu."""
    return PlaylistExportTarget(
        TARGET_ID, TARGET_LABEL, lambda playlist_id: run_export(context, playlist_id)
    )


def _read_existing(xml_path: Path) -> bytes | None:
    try:
        size = xml_path.stat().st_size
    except FileNotFoundError:
        return None
    if size > MAX_XML_BYTES:
        raise ExportError(
            f'"{xml_path.name}" is larger than 50 MB, so MTEE will not read it. '
            "Export to another file instead."
        )
    return xml_path.read_bytes()


def _previous_node_name(context: PluginContext, playlist_id: str) -> str | None:
    row = (
        context.database.connection()
        .execute(f"SELECT node_name FROM {TABLE} WHERE playlist_id = ?", (playlist_id,))
        .fetchone()
    )
    return str(row["node_name"]) if row is not None else None


def _count(value: int, one: str, many: str) -> str:
    return f"{value} {one if value == 1 else many}"
