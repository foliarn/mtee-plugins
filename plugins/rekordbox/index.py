"""The index of the Rekordbox cue sheets of the library: which track each sheet describes, and its
tracklist. The index is built at scan and kept in the plugin's own table.

``has_chapters`` and ``chapters`` run on job threads. They read the plugin's table; ``chapters``
also re-reads one sheet when its file changed. Audio files are never opened: a sheet is read as
bytes, and the library gives the paths and tags of the tracks.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mtee.plugins.api import Chapter, JobContext, LibraryTrack, PluginContext

from .cue import MAX_BYTES, CueError, CueSheet, CueTrack, parse_cue
from .matching import match_cue, pair_folder

TABLE = "rekordbox_cue"
# SQLite accepts up to 999 host parameters in old builds; stay well below.
CHUNK = 500


@dataclass
class _LibraryIndex:
    """The readable library tracks, keyed as the linking and the pairing need them."""

    by_path: dict[str, LibraryTrack] = field(default_factory=dict)
    by_folder: dict[str, list[LibraryTrack]] = field(default_factory=dict)
    by_title: dict[str, list[LibraryTrack]] = field(default_factory=dict)
    by_artist_title: dict[str, list[LibraryTrack]] = field(default_factory=dict)


def has_chapters(context: PluginContext, track_ids: Sequence[str]) -> set[str]:
    """The track identifiers among ``track_ids`` that have an indexed tracklist."""
    ids = list(dict.fromkeys(track_ids))
    found: set[str] = set()
    connection = context.database.connection()
    for start in range(0, len(ids), CHUNK):
        chunk = ids[start : start + CHUNK]
        marks = ",".join("?" * len(chunk))
        rows = connection.execute(
            f"SELECT track_id FROM {TABLE} WHERE track_id IN ({marks})", chunk
        ).fetchall()
        found.update(str(row["track_id"]) for row in rows)
    return found


def chapters(context: PluginContext, track_id: str) -> list[Chapter]:
    """The tracklist of ``track_id``, sorted by start. A sheet that changed is read again.

    A sheet that is gone or unreadable, or that no longer describes the track, removes the row.
    """
    row = (
        context.database.connection()
        .execute(
            f"SELECT cue_path, cue_mtime_ns, cue_size, chapters_json FROM {TABLE} "
            "WHERE track_id = ?",
            (track_id,),
        )
        .fetchone()
    )
    if row is None:
        return []
    cue = Path(str(row["cue_path"]))
    try:
        stat = os.stat(cue)
    except OSError:
        _delete_rows(context, [track_id])
        return []
    if stat.st_mtime_ns == row["cue_mtime_ns"] and stat.st_size == row["cue_size"]:
        try:
            return first_appearances(_from_json(str(row["chapters_json"])))
        except (ValueError, KeyError, TypeError):
            context.log.warning("Stored tracklist of %s is unreadable; reading it again.", track_id)
    return _relink(context, track_id, cue)


def index_root(context: PluginContext, root: Path, job_context: JobContext) -> None:
    """Index every cue sheet under ``root`` and store the tracklists of the tracks they pair with.

    A cancelled job stores nothing. The rows whose sheet lies under ``root`` and whose track was
    not written by this run are removed: their sheet is gone or no longer pairs with them.
    """
    folders = _cue_folders(root, job_context)
    if folders is None:
        return
    index = _library_index(context)
    writes: list[tuple[str, Path, os.stat_result, list[Chapter]]] = []
    for folder_key, (folder, cues) in folders.items():
        if job_context.is_cancelled:
            return
        sheets: dict[Path, tuple[CueSheet, os.stat_result]] = {}
        for cue in cues:
            loaded = _read_sheet(context, cue)
            if loaded is not None:
                sheets[cue] = loaded
        if not sheets:
            continue
        audios = [track.path for track in index.by_folder.get(folder_key, [])]
        pairs = pair_folder(((cue, sheet) for cue, (sheet, _) in sheets.items()), audios)
        for audio, cue in pairs.items():
            track = index.by_path.get(_path_key(str(audio)))
            if track is None:
                continue
            sheet, stat = sheets[cue]
            writes.append((track.track_id, cue, stat, _build_chapters(sheet, folder, index)))
    if job_context.is_cancelled:
        return
    written = {track_id for track_id, _, _, _ in writes}
    with context.database.transaction() as connection:
        for track_id, cue, stat, tracklist in writes:
            _store(connection, track_id, cue, stat, tracklist)
        stale = [
            (str(row["track_id"]),)
            for row in connection.execute(f"SELECT track_id, cue_path FROM {TABLE}").fetchall()
            if str(row["track_id"]) not in written and _is_under(str(row["cue_path"]), root)
        ]
        connection.executemany(f"DELETE FROM {TABLE} WHERE track_id = ?", stale)


def reindex_track(context: PluginContext, track_id: str) -> list[Chapter]:
    """Read the sheet of ``track_id`` again, store it and return its tracklist (job thread).

    Used after the plugin rewrote the sheet itself. The row is removed when the sheet no longer
    describes the track, as ``chapters`` does; the tracklist is then empty.
    """
    row = (
        context.database.connection()
        .execute(f"SELECT cue_path FROM {TABLE} WHERE track_id = ?", (track_id,))
        .fetchone()
    )
    if row is None:
        return []
    return _relink(context, track_id, Path(str(row["cue_path"])))


def index_all(context: PluginContext, job_context: JobContext) -> None:
    """Index every library folder. A folder that fails is logged and the others go on."""
    for root in context.library.roots():
        if job_context.is_cancelled:
            return
        try:
            index_root(context, root.path, job_context)
        except Exception:
            context.log.exception("Rekordbox index of a library folder failed")


def _cue_folders(root: Path, job_context: JobContext) -> dict[str, tuple[Path, list[Path]]] | None:
    """The folders under ``root`` that hold a cue sheet, with their sheets; None when cancelled.

    Hidden folders and files (a leading dot) are skipped, and so is any folder the system will
    not list: ``os.walk`` drops it silently.
    """
    found: dict[str, tuple[Path, list[Path]]] = {}
    for folder, dirnames, filenames in os.walk(root, onerror=lambda _error: None):
        if job_context.is_cancelled:
            return None
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        cues = sorted(
            Path(folder) / name
            for name in filenames
            if not name.startswith(".") and name.casefold().endswith(".cue")
        )
        if cues:
            found[_folder_key(Path(folder))] = (Path(folder), cues)
    return found


def _read_sheet(context: PluginContext, cue: Path) -> tuple[CueSheet, os.stat_result] | None:
    """Read and parse one cue sheet. Returns None, and logs why, when it cannot be used."""
    try:
        stat = os.stat(cue)
        if stat.st_size > MAX_BYTES:
            context.log.warning("Cue sheet %s skipped: larger than %d bytes", cue, MAX_BYTES)
            return None
        data = cue.read_bytes()
    except OSError as error:
        context.log.warning("Cue sheet %s skipped: %s", cue, error)
        return None
    try:
        return parse_cue(data), stat
    except CueError as error:
        context.log.warning("Cue sheet %s skipped: %s", cue, error)
        return None


def _relink(context: PluginContext, track_id: str, cue: Path) -> list[Chapter]:
    """Read one changed sheet again and store it for ``track_id``; remove the row when it no
    longer describes that track."""
    loaded = _read_sheet(context, cue)
    tracks = [track for track in context.library.tracks([track_id]) if track.readable]
    if loaded is None or not tracks or match_cue(cue, loaded[0], [tracks[0].path]) is None:
        _delete_rows(context, [track_id])
        return []
    sheet, stat = loaded
    tracklist = _build_chapters(sheet, cue.parent, _library_index(context))
    with context.database.transaction() as connection:
        _store(connection, track_id, cue, stat, tracklist)
    return tracklist


def _delete_rows(context: PluginContext, track_ids: Sequence[str]) -> None:
    with context.database.transaction() as connection:
        connection.executemany(
            f"DELETE FROM {TABLE} WHERE track_id = ?", [(track_id,) for track_id in track_ids]
        )


def _store(
    connection: sqlite3.Connection,
    track_id: str,
    cue: Path,
    stat: os.stat_result,
    tracklist: list[Chapter],
) -> None:
    connection.execute(
        f"INSERT OR REPLACE INTO {TABLE} "
        "(track_id, cue_path, cue_mtime_ns, cue_size, chapters_json) VALUES (?, ?, ?, ?, ?)",
        (track_id, str(cue), stat.st_mtime_ns, stat.st_size, _to_json(tracklist)),
    )


def _library_index(context: PluginContext) -> _LibraryIndex:
    index = _LibraryIndex()
    tracks = context.library.tracks(context.library.track_ids())
    for track in tracks:
        if not track.readable:
            continue
        index.by_path[_path_key(str(track.path))] = track
        index.by_folder.setdefault(_folder_key(track.path.parent), []).append(track)
        title = _key(track.title)
        if not title:
            continue
        index.by_title.setdefault(title, []).append(track)
        for name in _artist_names(track):
            key = _key(f"{name} - {track.title}")
            index.by_artist_title.setdefault(key, []).append(track)
    return index


def _build_chapters(sheet: CueSheet, folder: Path, index: _LibraryIndex) -> list[Chapter]:
    tracklist = [
        Chapter(
            start_seconds=track.start_seconds,
            title=track.title.strip() or f"Track {track.number:02d}",
            artist=track.performer,
            track_id=_link(track, folder, index),
            ref=str(track.number),
        )
        for track in sheet.tracks
    ]
    return first_appearances(tracklist)


def first_appearances(tracklist: Sequence[Chapter]) -> list[Chapter]:
    """The tracklist sorted by start, each song kept at its first appearance only.

    Rekordbox writes a new entry each time a deck is faded back in, so a song cut out and in again
    repeats. A song is its linked library track, or else its title and artist (case-folded).
    """
    seen: set[tuple[str, str]] = set()
    kept: list[Chapter] = []
    for chapter in sorted(tracklist, key=lambda item: item.start_seconds):
        key = (
            ("id", chapter.track_id)
            if chapter.track_id
            else (_key(chapter.title), _key(chapter.artist))
        )
        if key not in seen:
            seen.add(key)
            kept.append(chapter)
    return kept


def _link(track: CueTrack, folder: Path, index: _LibraryIndex) -> str:
    """The library track a cue track is, or "" when no link is certain.

    By the cue's ``FILE`` path first. Otherwise, with a performer, the one library track with the
    same title and performer; without one, the one library track whose "artist - title" equals the
    cue title. A title alone is never enough.
    """
    if track.file:
        path = Path(track.file)
        if not path.is_absolute():
            path = folder / path
        by_path = index.by_path.get(_path_key(str(path)))
        if by_path is not None:
            return by_path.track_id
    title = _key(track.title)
    if not title:
        return ""
    if track.performer:
        candidates = [
            candidate
            for candidate in index.by_title.get(title, [])
            if _key(track.performer) in {_key(name) for name in _artist_names(candidate)}
        ]
    else:
        candidates = index.by_artist_title.get(title, [])
    unique = {candidate.track_id for candidate in candidates}
    return unique.pop() if len(unique) == 1 else ""


def _artist_names(track: LibraryTrack) -> list[str]:
    """Each artist of a track, and the joined list when there are several."""
    names = [artist for artist in track.artists if artist.strip()]
    if len(names) > 1:
        names.append(", ".join(names))
    return names


def _is_under(path_text: str, root: Path) -> bool:
    return _path_key(path_text).startswith(os.path.join(_path_key(str(root)), ""))


def _path_key(text: str) -> str:
    """The comparison key of a path: slashes as the platform's, normalised, case-folded."""
    return os.path.normcase(os.path.normpath(text.replace("/", os.sep)))


def _folder_key(folder: Path) -> str:
    return _path_key(str(folder))


def _key(text: str) -> str:
    return text.strip().casefold()


def _to_json(tracklist: list[Chapter]) -> str:
    return json.dumps(
        [
            {
                "start": chapter.start_seconds,
                "title": chapter.title,
                "artist": chapter.artist,
                "track_id": chapter.track_id,
                "ref": chapter.ref,
            }
            for chapter in tracklist
        ],
        ensure_ascii=False,
    )


def _from_json(text: str) -> list[Chapter]:
    data: list[dict[str, Any]] = json.loads(text)
    return sorted(
        (
            Chapter(
                start_seconds=float(item["start"]),
                title=str(item["title"]),
                artist=str(item.get("artist", "")),
                track_id=str(item.get("track_id", "")),
                # Rows stored before ``ref`` existed raise KeyError: chapters() reads them again.
                ref=str(item["ref"]),
            )
            for item in data
        ),
        key=lambda chapter: chapter.start_seconds,
    )
