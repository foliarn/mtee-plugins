"""Matching a cue to its recording by name, in the same folder only; synthetic files in tmp_path."""

from __future__ import annotations

from pathlib import Path

from mtee.plugins.rekordbox.cue import CueSheet, parse_cue  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.matching import candidate_stems, match_cue, pair_folder  # pyright: ignore[reportMissingImports]


def _sheet(file: str, performer: str = "foliarn") -> CueSheet:
    lines = [
        'REM RECORDED_BY "rekordbox-dj"',
        f'PERFORMER "{performer}"' if performer else "",
        f'FILE "{file}" WAVE',
        "TRACK 01 AUDIO",
        "INDEX 01 00:00:00",
    ]
    return parse_cue("\r\n".join(line for line in lines if line).encode("utf-8"))


def _touch(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"")
    return path


def test_prefixed_recording_matches_its_cue(tmp_path: Path) -> None:
    folder = tmp_path / "FUN IMPRO"
    cue = folder / "01 FUN IMPRO.cue"
    audio = _touch(folder, "foliarn - 01 FUN IMPRO.wav")
    assert match_cue(cue, _sheet("01 FUN IMPRO.wav"), [audio]) == audio


def test_recording_renamed_after_rekordbox_wrote_it_is_not_matched(tmp_path: Path) -> None:
    folder = tmp_path / "IMPRO INTO BLC"
    cue = folder / "01 REC-2025-02-27.cue"
    audio = _touch(folder, "foliarn - UKG MIX IMPRO 1H INTO DJ BLC 02-27.wav")
    assert match_cue(cue, _sheet("01 REC-2025-02-27.wav"), [audio]) is None


def test_unprefixed_name_matches_too(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    cue = folder / "01 test imroo.cue"
    audio = _touch(folder, "01 test imroo.wav")
    assert match_cue(cue, _sheet("01 test imroo.wav"), [audio]) == audio


def test_match_is_case_insensitive(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    cue = folder / "01 Final camera 1.cue"
    audio = _touch(folder, "FOLIARN - 01 final CAMERA 1.WAV")
    assert match_cue(cue, _sheet("01 Final camera 1.wav"), [audio]) == audio


def test_audio_in_another_folder_is_not_matched(tmp_path: Path) -> None:
    cue = tmp_path / "a" / "01 X.cue"
    audio = _touch(tmp_path / "b", "foliarn - 01 X.wav")
    assert match_cue(cue, _sheet("01 X.wav"), [audio]) is None


def test_non_audio_file_is_not_matched(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    cue = folder / "01 X.cue"
    text = _touch(folder, "foliarn - 01 X.txt")
    assert match_cue(cue, _sheet("01 X.wav"), [text]) is None


def test_cue_without_audio_has_no_match(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    cue = folder / "01 mix fini ggwp (demo).cue"
    assert match_cue(cue, _sheet("01 mix fini ggwp (demo).wav"), []) is None


def test_exact_stem_wins_when_two_audios_match(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    cue = folder / "01 A.cue"
    exact = _touch(folder, "01 A.wav")
    prefixed = _touch(folder, "foliarn - 01 A.wav")
    assert match_cue(cue, _sheet("01 A.wav"), [prefixed, exact]) == exact


def test_candidate_stems_are_casefolded_and_prefixed_only_with_a_performer(tmp_path: Path) -> None:
    cue = tmp_path / "01 X.cue"
    assert candidate_stems(cue, _sheet("Other Name.wav")) == {
        "01 x",
        "other name",
        "foliarn - 01 x",
        "foliarn - other name",
    }
    assert candidate_stems(cue, _sheet("01 X.wav", performer="")) == {"01 x"}


def test_folder_of_three_cues_pairs_each_one(tmp_path: Path) -> None:
    folder = tmp_path / "Les bons mix"
    names = ["01 REC-2025-08-18", "01 NOOOOOO LA LOOPIZIA", "01 cool kettama"]
    cues = []
    audios = []
    for name in names:
        cues.append((folder / f"{name}.cue", _sheet(f"{name}.wav")))
        audios.append(_touch(folder, f"foliarn - {name}.wav"))

    pairs = pair_folder(cues, audios)

    assert pairs == {audio: cue for (cue, _), audio in zip(cues, audios, strict=True)}


def test_audio_claimed_by_two_cues_goes_to_the_cue_with_its_stem(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    audio = _touch(folder, "01 shared.wav")
    own = (folder / "01 shared.cue", _sheet("01 shared.wav", performer=""))
    other = (folder / "02 other.cue", _sheet("01 shared.wav", performer=""))

    assert pair_folder([other, own], [audio]) == {audio: own[0]}


def test_audio_claimed_by_two_cues_with_no_stem_match_gets_none(tmp_path: Path) -> None:
    folder = tmp_path / "f"
    audio = _touch(folder, "01 shared.wav")
    first = (folder / "02 a.cue", _sheet("01 shared.wav", performer=""))
    second = (folder / "03 b.cue", _sheet("01 shared.wav", performer=""))

    assert pair_folder([first, second], [audio]) == {}
