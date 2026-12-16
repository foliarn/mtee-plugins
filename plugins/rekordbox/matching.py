"""Matching a .cue to the recording it describes, by file name only. Pure: no file is read here.

A cue matches an audio file in the same folder when the audio stem (case-insensitive) is the cue
stem or the stem of the cue's disc ``FILE``, each optionally prefixed by ``"<PERFORMER> - "``.
Nothing looser: a renamed recording is not matched.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path, PureWindowsPath

from .cue import CueSheet

# The same set as the library scanner of MTEE (src/mtee/services/library_scanner.py).
AUDIO_SUFFIXES = frozenset(
    {
        ".aif",
        ".aiff",
        ".ape",
        ".flac",
        ".m4a",
        ".m4b",
        ".mp3",
        ".mpc",
        ".oga",
        ".ogg",
        ".opus",
        ".wav",
        ".wv",
    }
)


def candidate_stems(cue_path: Path, sheet: CueSheet) -> set[str]:
    """The casefolded stems an audio file may have to be this cue's recording."""
    bases = {cue_path.stem}
    if sheet.file:
        bases.add(PureWindowsPath(sheet.file).stem)
    stems = set(bases)
    if sheet.performer:
        stems.update(f"{sheet.performer} - {base}" for base in bases)
    return {stem.casefold() for stem in stems}


def match_cue(cue_path: Path, sheet: CueSheet, audio_paths: Iterable[Path]) -> Path | None:
    """The audio file in the cue's folder that this cue describes, or None when not exactly one."""
    stems = candidate_stems(cue_path, sheet)
    cue_stem = cue_path.stem.casefold()
    matches = [
        audio
        for audio in audio_paths
        if _same_folder(audio.parent, cue_path.parent)
        and audio.suffix.casefold() in AUDIO_SUFFIXES
        and audio.stem.casefold() in stems
    ]
    if len(matches) == 1:
        return matches[0]
    exact = [audio for audio in matches if audio.stem.casefold() == cue_stem]
    if len(exact) == 1:
        return exact[0]
    return None


def pair_folder(
    cue_paths_with_sheets: Iterable[tuple[Path, CueSheet]],
    audio_paths: Iterable[Path],
) -> dict[Path, Path]:
    """Map each audio file to the one cue describing it. An audio claimed by several cues goes to
    the cue whose stem equals its own stem; when there is no such cue, the audio gets none."""
    audios = list(audio_paths)
    claims: dict[Path, list[Path]] = {}
    for cue_path, sheet in cue_paths_with_sheets:
        audio = match_cue(cue_path, sheet, audios)
        if audio is not None:
            claims.setdefault(audio, []).append(cue_path)

    pairs: dict[Path, Path] = {}
    for audio, cues in claims.items():
        if len(cues) == 1:
            pairs[audio] = cues[0]
            continue
        same_stem = [cue for cue in cues if cue.stem.casefold() == audio.stem.casefold()]
        if len(same_stem) == 1:
            pairs[audio] = same_stem[0]
    return pairs


def _same_folder(first: Path, second: Path) -> bool:
    return os.path.normcase(str(first)) == os.path.normcase(str(second))
