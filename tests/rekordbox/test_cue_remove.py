"""cue.remove_track: the TRACK block goes, the next numbers drop by one, other bytes stay."""

from __future__ import annotations

import codecs
from dataclasses import replace

import pytest

from mtee.plugins.rekordbox.cue import CueError, parse_cue, remove_track  # pyright: ignore[reportMissingImports]

HEADER = [
    'REM GENRE "UK Garage"',
    'REM RECORDED_BY "rekordbox-dj"',
    'PERFORMER "foliarn"',
    'TITLE "Set"',
    'FILE "set.wav" WAVE',
]


def _track(number: str, title: str, start: str, indent: str = "  ") -> list[str]:
    return [
        f"{indent}TRACK {number} AUDIO",
        f'{indent}  TITLE "{title}"',
        f'{indent}  PERFORMER "Artist {title}"',
        f"{indent}  INDEX 01 {start}",
    ]


def _sheet(lines: list[str], eol: str = "\n") -> bytes:
    return (eol.join(lines) + eol).encode("utf-8")


def _three() -> list[str]:
    return (
        HEADER
        + _track("01", "One", "00:00:00")
        + _track("02", "Two", "00:05:00")
        + _track("03", "Three", "00:10:00")
    )


def test_remove_the_middle_track_renumbers_the_following_ones() -> None:
    data = _sheet(_three())
    expected = _sheet(HEADER + _track("01", "One", "00:00:00") + _track("02", "Three", "00:10:00"))
    assert remove_track(data, 2) == expected


def test_remove_the_first_track_renumbers_all_others() -> None:
    data = _sheet(_three())
    expected = _sheet(HEADER + _track("01", "Two", "00:05:00") + _track("02", "Three", "00:10:00"))
    assert remove_track(data, 1) == expected


def test_remove_the_last_track_drops_the_end_of_the_file() -> None:
    data = _sheet(_three())
    expected = _sheet(HEADER + _track("01", "One", "00:00:00") + _track("02", "Two", "00:05:00"))
    assert remove_track(data, 3) == expected


def test_the_zero_padding_width_is_kept() -> None:
    lines = HEADER + _track("001", "A", "00:00:00") + _track("002", "B", "00:01:00")
    lines += _track("010", "C", "00:02:00") + _track("100", "D", "00:03:00")
    data = _sheet(lines)
    result = remove_track(data, 2)
    text = result.decode("utf-8")
    assert "TRACK 001 AUDIO" in text
    assert "TRACK 009 AUDIO" in text
    assert "TRACK 099 AUDIO" in text
    assert "TRACK 010" not in text
    assert "TRACK 100" not in text
    assert "TRACK 002" not in text


def test_a_two_digit_track_renumbered_to_one_digit_keeps_its_width() -> None:
    lines = HEADER + _track("01", "A", "00:00:00") + _track("10", "B", "00:01:00")
    result = remove_track(_sheet(lines), 1)
    assert b"TRACK 09 AUDIO" in result


def test_crlf_line_endings_are_kept_on_every_line() -> None:
    data = _sheet(_three(), eol="\r\n")
    expected = _sheet(
        HEADER + _track("01", "One", "00:00:00") + _track("02", "Three", "00:10:00"), eol="\r\n"
    )
    result = remove_track(data, 2)
    assert result == expected
    assert b"\n" not in result.replace(b"\r\n", b"")


def test_mixed_line_endings_are_kept_line_by_line() -> None:
    data = _sheet(HEADER + _track("01", "One", "00:00:00"), eol="\n")
    data = (
        data + b"TRACK 02 AUDIO\r\n  INDEX 01 00:05:00\r\nTRACK 03 AUDIO\r\n  INDEX 01 00:06:00\r\n"
    )
    result = remove_track(data, 1)
    assert result == (
        _sheet(HEADER, eol="\n")
        + b"TRACK 01 AUDIO\r\n  INDEX 01 00:05:00\r\n"
        + b"TRACK 02 AUDIO\r\n  INDEX 01 00:06:00\r\n"
    )


def test_a_utf8_bom_is_kept() -> None:
    data = codecs.BOM_UTF8 + _sheet(_three())
    expected = codecs.BOM_UTF8 + _sheet(
        HEADER + _track("01", "One", "00:00:00") + _track("02", "Three", "00:10:00")
    )
    result = remove_track(data, 2)
    assert result == expected
    assert result.startswith(codecs.BOM_UTF8)


def test_utf8_accents_are_kept_byte_for_byte() -> None:
    lines = HEADER + _track("01", "Été", "00:00:00") + _track("02", "Café ñ", "00:05:00")
    data = _sheet(lines)
    result = remove_track(data, 1)
    assert result == _sheet(HEADER + _track("01", "Café ñ", "00:05:00"))


def test_cp1252_is_kept_byte_for_byte() -> None:
    lines = HEADER + _track("01", "Café", "00:00:00") + _track("02", "Naïve", "00:05:00")
    data = _sheet(lines).decode("utf-8").encode("cp1252")
    result = remove_track(data, 1)
    expected = _sheet(HEADER + _track("01", "Naïve", "00:05:00")).decode("utf-8").encode("cp1252")
    assert result == expected
    assert b"\xe9" not in result
    assert b"Na\xefve" in result


def test_cp1252_with_a_bom_keeps_the_bom() -> None:
    data = (
        codecs.BOM_UTF8
        + _sheet(HEADER + _track("01", "Café", "00:00:00")).decode("utf-8").encode("cp1252")
        + _sheet(_track("02", "Next", "00:05:00")).decode("utf-8").encode("cp1252")
    )
    result = remove_track(data, 1)
    assert result.startswith(codecs.BOM_UTF8)
    assert result.endswith(
        _sheet(_track("01", "Next", "00:05:00")).decode("utf-8").encode("cp1252")
    )


def test_lines_before_the_first_track_and_the_other_tracks_are_untouched() -> None:
    lines = [
        *HEADER,
        "  REM   spaced  comment ",
        'TITLE   "  odd  "',
        *_track("01", "One", "00:00:00", indent="\t"),
        *_track("02", "Two", "00:05:00", indent="\t"),
    ]
    data = _sheet(lines)
    result = remove_track(data, 1)
    assert result == _sheet(
        [
            *HEADER,
            "  REM   spaced  comment ",
            'TITLE   "  odd  "',
            "\tTRACK 01 AUDIO",
            '\t  TITLE "Two"',
            '\t  PERFORMER "Artist Two"',
            "\t  INDEX 01 00:05:00",
        ]
    )


def test_a_rem_inside_the_removed_block_goes_and_one_in_the_next_track_stays() -> None:
    lines = HEADER + _track("01", "One", "00:00:00") + ["  REM NOTE inside one"]
    lines += [*_track("02", "Two", "00:05:00"), "  REM NOTE inside two"]
    result = remove_track(_sheet(lines), 1)
    assert b"inside one" not in result
    assert b"inside two" in result


def test_the_trailing_space_and_case_of_the_keyword_are_kept() -> None:
    lines = [*HEADER, "track 01 AUDIO", '  TITLE "One"', "  INDEX 01 00:00:00  "]
    lines += ["track 02 AUDIO", '  TITLE "Two"', "  INDEX 01 00:05:00"]
    result = remove_track(_sheet(lines), 1)
    assert result == _sheet([*HEADER, "track 01 AUDIO", '  TITLE "Two"', "  INDEX 01 00:05:00"])


def test_parse_after_removal_is_the_parse_before_minus_that_track() -> None:
    data = _sheet(_three())
    before = parse_cue(data)
    after = parse_cue(remove_track(data, 2))
    expected = tuple(
        replace(track, number=track.number - 1 if track.number > 2 else track.number)
        for track in before.tracks
        if track.number != 2
    )
    assert after.tracks == expected
    assert (after.title, after.performer, after.file, after.recorded_by) == (
        before.title,
        before.performer,
        before.file,
        before.recorded_by,
    )


def test_missing_track_number_raises() -> None:
    with pytest.raises(CueError):
        remove_track(_sheet(_three()), 4)


def test_track_zero_missing_raises() -> None:
    with pytest.raises(CueError):
        remove_track(_sheet(_three()), 0)


def test_the_only_track_cannot_be_removed() -> None:
    data = _sheet(HEADER + _track("01", "Only", "00:00:00"))
    with pytest.raises(CueError):
        remove_track(data, 1)


def test_a_duplicated_track_number_raises() -> None:
    lines = HEADER + _track("01", "One", "00:00:00") + _track("01", "Again", "00:05:00")
    with pytest.raises(CueError):
        remove_track(_sheet(lines), 1)


def test_an_unreadable_sheet_raises() -> None:
    with pytest.raises(CueError):
        remove_track(b"REM nothing here\n", 1)
    with pytest.raises(CueError):
        remove_track(b"\x81\x8d\x8f\x90\x9d" + _sheet(_three()), 1)


def test_the_input_is_never_changed() -> None:
    data = _sheet(_three())
    snapshot = bytes(data)
    remove_track(data, 2)
    assert data == snapshot
