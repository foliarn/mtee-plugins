"""Parser for the .cue sheets Rekordbox writes beside a recording. Pure: bytes in, a sheet out.

Rekordbox writes ``INDEX 01`` as ``HH:MM:SS`` (``REM RECORDED_BY "rekordbox-dj"``); any other
cue uses the standard ``MM:SS:FF`` with 75 frames per second. Both are read here.
"""

from __future__ import annotations

import codecs
import re
from dataclasses import dataclass

MAX_BYTES = 2 * 1024 * 1024
MAX_TRACKS = 999
FRAMES_PER_SECOND = 75
REKORDBOX_RECORDER = "rekordbox-dj"

_LINE_BREAK = re.compile(r"\r\n|\n|\r")
_INDEX = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2})$")
_TRACK = re.compile(r"^(\d+)\s+\S+$")
_LINES = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")
_TRACK_LINE = re.compile(r"^(\s*TRACK\s+)(\d+)(\s.*)?$", re.IGNORECASE | re.DOTALL)


class CueError(ValueError):
    """The cue cannot be read: malformed, too large, too many tracks, or no track."""


@dataclass(frozen=True)
class CueTrack:
    """One TRACK with its INDEX 01. ``file`` and ``performer`` are empty when the cue has none."""

    number: int
    title: str
    performer: str
    file: str
    start_seconds: float


@dataclass(frozen=True)
class CueSheet:
    """A parsed cue: the disc fields, then the tracks in cue order."""

    title: str
    performer: str
    file: str
    recorded_by: str
    tracks: tuple[CueTrack, ...]


@dataclass
class _TrackDraft:
    number: int
    title: str = ""
    performer: str = ""
    file: str = ""
    index: str | None = None


def parse_cue(data: bytes) -> CueSheet:
    """Parse the bytes of a cue sheet. Raises CueError when the sheet cannot be read."""
    if len(data) > MAX_BYTES:
        raise CueError(f"cue sheet larger than {MAX_BYTES} bytes")
    text = _decode(data)

    disc_title = ""
    disc_performer = ""
    disc_file = ""
    recorded_by = ""
    drafts: list[_TrackDraft] = []
    current: _TrackDraft | None = None

    for number, raw_line in enumerate(_LINE_BREAK.split(text), start=1):
        line = raw_line.strip()
        if not line:
            continue
        keyword, rest = _split_first(line)
        keyword = keyword.upper()
        try:
            if keyword == "REM":
                key, value = _split_first(rest)
                if key.upper() == "RECORDED_BY":
                    recorded_by = _quoted_value(value)
            elif keyword == "TRACK":
                match = _TRACK.match(rest)
                if match is None:
                    raise CueError("TRACK needs a number and a type")
                if len(drafts) >= MAX_TRACKS:
                    raise CueError(f"more than {MAX_TRACKS} tracks")
                current = _TrackDraft(number=int(match.group(1)))
                drafts.append(current)
            elif keyword == "TITLE":
                if current is None:
                    disc_title = _quoted_value(rest)
                else:
                    current.title = _quoted_value(rest)
            elif keyword == "PERFORMER":
                if current is None:
                    disc_performer = _quoted_value(rest)
                else:
                    current.performer = _quoted_value(rest)
            elif keyword == "FILE":
                name = _file_name(rest)
                if current is None:
                    disc_file = name
                else:
                    current.file = name
            elif keyword == "INDEX":
                parts = rest.split()
                if (
                    current is not None
                    and len(parts) == 2
                    and parts[0] in {"01", "1"}
                    and current.index is None
                ):
                    current.index = parts[1]
        except CueError as error:
            raise CueError(f"line {number}: {error}") from None

    if not drafts:
        raise CueError("no TRACK in the cue sheet")

    tracks = tuple(
        CueTrack(
            number=draft.number,
            title=draft.title,
            performer=draft.performer,
            file=draft.file,
            start_seconds=_seconds(draft.index, recorded_by),
        )
        for draft in drafts
        if draft.index is not None
    )
    return CueSheet(
        title=disc_title,
        performer=disc_performer,
        file=disc_file,
        recorded_by=recorded_by,
        tracks=tracks,
    )


def _decode(data: bytes) -> str:
    _, body, codec = _split_codec(data)
    return body.decode(codec)


def _split_codec(data: bytes) -> tuple[bytes, bytes, str]:
    """The BOM (kept apart), the body after it, and the codec the body is read with.

    UTF-8 first, then cp1252. Encoding the decoded text with that codec gives back the bytes.
    """
    prefix = b""
    body = data
    if data.startswith(codecs.BOM_UTF8):
        prefix, body = codecs.BOM_UTF8, data[len(codecs.BOM_UTF8) :]
    try:
        body.decode("utf-8")
        return prefix, body, "utf-8"
    except UnicodeDecodeError:
        try:
            body.decode("cp1252")
        except UnicodeDecodeError as error:
            raise CueError("cue sheet is neither UTF-8 nor cp1252") from error
        return prefix, body, "cp1252"


def _split_first(text: str) -> tuple[str, str]:
    """Split ``text`` at its first run of whitespace: (first word, the rest, stripped)."""
    parts = text.strip().split(None, 1)
    if not parts:
        return "", ""
    return parts[0], parts[1].strip() if len(parts) == 2 else ""


def _quoted_value(rest: str) -> str:
    """The value of a command: the text between the quotes, or the rest of the line unquoted."""
    rest = rest.strip()
    if not rest.startswith('"'):
        return rest
    end = rest.rfind('"')
    if end == 0:
        raise CueError("unterminated quote")
    return rest[1:end]


def _file_name(rest: str) -> str:
    """The name of ``FILE "<name>" <TYPE>``; an unquoted name loses its trailing type."""
    rest = rest.strip()
    if rest.startswith('"'):
        return _quoted_value(rest)
    parts = rest.rsplit(None, 1)
    return parts[0] if len(parts) == 2 else rest


def _seconds(index: str | None, recorded_by: str) -> float:
    if index is None:
        raise CueError("INDEX 01 has no time")
    if recorded_by.lower() == REKORDBOX_RECORDER:
        match = _INDEX.match(index)
        if match is None:
            raise CueError(f"INDEX 01 {index!r} is not HH:MM:SS")
        hours, minutes, seconds = (int(part) for part in match.groups())
        if minutes > 59 or seconds > 59:
            raise CueError(f"INDEX 01 {index!r} has a field out of range")
        return float(hours * 3600 + minutes * 60 + seconds)
    match = _INDEX.match(index)
    if match is None:
        raise CueError(f"INDEX 01 {index!r} is not MM:SS:FF")
    minutes, seconds, frames = (int(part) for part in match.groups())
    if seconds > 59 or frames >= FRAMES_PER_SECOND:
        raise CueError(f"INDEX 01 {index!r} has a field out of range")
    return minutes * 60 + seconds + frames / FRAMES_PER_SECOND


def remove_track(data: bytes, track_number: int) -> bytes:
    """The bytes of the sheet without TRACK ``track_number``; every other byte is unchanged.

    The block of the track runs from its TRACK line up to the next TRACK line (or the end of the
    file). The TRACK lines after it are renumbered down by one, keeping their zero-padding and
    the rest of each line. The BOM, the encoding (UTF-8 or cp1252) and each line break stay as
    they were. CueError when the sheet is unreadable, the track does not exist or is not unique,
    it is the only track, or a renumbering would go below zero.
    """
    parse_cue(data)
    prefix, body, codec = _split_codec(data)
    lines = _LINES.findall(body.decode(codec))
    track_lines = [
        index for index, line in enumerate(lines) if _TRACK_LINE.match(_content(line)) is not None
    ]
    targets = [index for index in track_lines if _track_number(lines[index]) == track_number]
    if not targets:
        raise CueError(f"no TRACK {track_number} in the cue sheet")
    if len(targets) > 1:
        raise CueError(f"TRACK {track_number} appears more than once")
    if len(track_lines) == 1:
        raise CueError("cannot remove the only track of the cue sheet")

    start = targets[0]
    position = track_lines.index(start)
    end = track_lines[position + 1] if position + 1 < len(track_lines) else len(lines)
    following = set(track_lines[position + 1 :])

    kept: list[str] = []
    for index, line in enumerate(lines):
        if start <= index < end:
            continue
        kept.append(_renumber(line) if index in following else line)
    result = prefix + "".join(kept).encode(codec)
    parse_cue(result)
    return result


def _content(line: str) -> str:
    """A line without its line break."""
    return line.rstrip("\r\n")


def _track_number(line: str) -> int:
    match = _TRACK_LINE.match(_content(line))
    if match is None:
        raise CueError("not a TRACK line")
    return int(match.group(2))


def _renumber(line: str) -> str:
    """The TRACK line with its number one lower; the digit width, the rest and the break stay."""
    content = _content(line)
    match = _TRACK_LINE.match(content)
    if match is None:
        raise CueError("not a TRACK line")
    digits = match.group(2)
    number = int(digits) - 1
    if number < 0:
        raise CueError("cannot renumber a track below zero")
    renumbered = match.group(1) + f"{number:0{len(digits)}d}" + (match.group(3) or "")
    return renumbered + line[len(content) :]
