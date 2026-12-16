"""The cue parser: both time formats, encodings, quoting, optional track fields, and the errors."""

from __future__ import annotations

import pytest

from mtee.plugins.rekordbox.cue import MAX_BYTES, MAX_TRACKS, CueError, parse_cue  # pyright: ignore[reportMissingImports]

REKORDBOX_HEADER = [
    "REM DATE 2025-06-26 12:59 AM",
    'REM RECORDED_BY "rekordbox-dj"',
    'TITLE "boomkeur rec 1"',
    'PERFORMER "foliarn"',
    'FILE "01 boomkeur rec 1.wav" WAVE',
]


def _cue(lines: list[str], newline: str = "\r\n") -> bytes:
    return (newline.join(lines) + newline).encode("utf-8")


def test_rekordbox_index_is_hours_minutes_seconds() -> None:
    sheet = parse_cue(
        _cue(
            [
                *REKORDBOX_HEADER,
                "\tTRACK 01 AUDIO",
                '\t\tTITLE "Pushing (Intro)"',
                '\t\tPERFORMER "MPH"',
                '\t\tFILE "C:/Music/Pushing (Intro).flac" WAVE',
                "\t\tINDEX 01 00:00:00",
                "\tTRACK 02 AUDIO",
                '\t\tTITLE "ROBUISTT - FREEDOM DUB"',
                '\t\tFILE "C:/Music/ROBUISTT - FREEDOM DUB.wav" WAVE',
                "\t\tINDEX 01 01:02:50",
            ]
        )
    )
    assert sheet.recorded_by == "rekordbox-dj"
    assert sheet.tracks[-1].start_seconds == 3770.0
    assert sheet.tracks[-1].title == "ROBUISTT - FREEDOM DUB"


def test_rekordbox_time_is_read_even_when_the_recorder_is_written_in_capitals() -> None:
    sheet = parse_cue(
        _cue(
            [
                'REM RECORDED_BY "Rekordbox-DJ"',
                'FILE "a.wav" WAVE',
                "TRACK 01 AUDIO",
                "INDEX 01 00:09:04",
            ]
        )
    )
    assert sheet.tracks[0].start_seconds == 544.0


def test_standard_index_is_minutes_seconds_frames() -> None:
    sheet = parse_cue(_cue(['FILE "a.wav" WAVE', "TRACK 01 AUDIO", "INDEX 01 01:02:50"]))
    assert sheet.recorded_by == ""
    assert sheet.tracks[0].start_seconds == pytest.approx(62 + 50 / 75)


def test_standard_index_rejects_seconds_and_frames_out_of_range() -> None:
    with pytest.raises(CueError):
        parse_cue(_cue(['FILE "a.wav" WAVE', "TRACK 01 AUDIO", "INDEX 01 01:60:00"]))
    with pytest.raises(CueError):
        parse_cue(_cue(['FILE "a.wav" WAVE', "TRACK 01 AUDIO", "INDEX 01 01:02:75"]))


def test_rekordbox_index_rejects_minutes_and_seconds_out_of_range() -> None:
    with pytest.raises(CueError):
        parse_cue(_cue([*REKORDBOX_HEADER, "TRACK 01 AUDIO", "INDEX 01 01:02:60"]))
    with pytest.raises(CueError):
        parse_cue(_cue([*REKORDBOX_HEADER, "TRACK 01 AUDIO", "INDEX 01 01:60:00"]))


def test_index_that_is_not_a_time_is_an_error() -> None:
    with pytest.raises(CueError):
        parse_cue(_cue([*REKORDBOX_HEADER, "TRACK 01 AUDIO", "INDEX 01 soon"]))


def test_utf8_bom_is_skipped() -> None:
    data = b"\xef\xbb\xbf" + _cue(
        ['TITLE "Bom"', "FILE a.wav WAVE", "TRACK 01 AUDIO", "INDEX 01 00:01:00"]
    )
    sheet = parse_cue(data)
    assert sheet.title == "Bom"
    assert sheet.tracks[0].start_seconds == 1.0


def test_cp1252_is_used_when_the_bytes_are_not_utf8() -> None:
    data = _cue(
        [
            'TITLE "Caf\u00e9 IMPRO"',
            'PERFORMER "foliarn"',
            "FILE a.wav WAVE",
            "TRACK 01 AUDIO",
            "INDEX 01 00:00:00",
        ]
    )
    data = data.decode("utf-8").encode("cp1252")
    sheet = parse_cue(data)
    assert sheet.title == "Caf\u00e9 IMPRO"


def test_undecodable_bytes_are_an_error() -> None:
    with pytest.raises(CueError):
        parse_cue(b'TITLE "\x81"\r\nTRACK 01 AUDIO\r\nINDEX 01 00:00:00\r\n')


def test_crlf_and_lf_give_the_same_sheet() -> None:
    lines = [*REKORDBOX_HEADER, "TRACK 01 AUDIO", '\tTITLE "A"', "\tINDEX 01 00:10:00"]
    assert parse_cue(_cue(lines, "\r\n")) == parse_cue(_cue(lines, "\n"))


def test_track_file_and_performer_are_optional() -> None:
    sheet = parse_cue(
        _cue(
            [
                *REKORDBOX_HEADER,
                "TRACK 01 AUDIO",
                '\tTITLE "Only a title"',
                "\tINDEX 01 00:00:00",
            ]
        )
    )
    track = sheet.tracks[0]
    assert track.title == "Only a title"
    assert track.performer == ""
    assert track.file == ""


def test_disc_file_and_track_file_are_kept_apart() -> None:
    sheet = parse_cue(
        _cue(
            [
                'FILE "01 FUN IMPRO.wav" WAVE',
                'TITLE "FUN IMPRO"',
                'PERFORMER "foliarn"',
                "TRACK 01 AUDIO",
                '\tFILE "C:/Music/Higgo - Lost Files.mp3" WAVE',
                "\tINDEX 01 00:00:00",
            ]
        )
    )
    assert sheet.file == "01 FUN IMPRO.wav"
    assert sheet.title == "FUN IMPRO"
    assert sheet.performer == "foliarn"
    assert sheet.tracks[0].file == "C:/Music/Higgo - Lost Files.mp3"


def test_quoted_apostrophes_are_kept() -> None:
    sheet = parse_cue(
        _cue(["TRACK 01 AUDIO", '\tTITLE "Doin\' it featuring MC DT"', "\tINDEX 01 00:00:00"])
    )
    assert sheet.tracks[0].title == "Doin' it featuring MC DT"


def test_unquoted_values_are_read() -> None:
    sheet = parse_cue(
        _cue(
            [
                "TITLE mix",
                "PERFORMER foliarn",
                "FILE mix.wav WAVE",
                "TRACK 01 AUDIO",
                "INDEX 01 00:00:00",
            ]
        )
    )
    assert sheet.title == "mix"
    assert sheet.performer == "foliarn"
    assert sheet.file == "mix.wav"


def test_title_without_performer_is_not_split() -> None:
    sheet = parse_cue(
        _cue(["TRACK 01 AUDIO", '\tTITLE "ROBUISTT - FREEDOM DUB"', "\tINDEX 01 00:00:00"])
    )
    assert sheet.tracks[0].title == "ROBUISTT - FREEDOM DUB"
    assert sheet.tracks[0].performer == ""


def test_index_00_is_ignored_and_a_track_without_index_01_is_dropped() -> None:
    sheet = parse_cue(
        _cue(
            [
                "TRACK 01 AUDIO",
                "\tINDEX 00 00:00:00",
                "TRACK 02 AUDIO",
                "\tINDEX 01 00:05:00",
                "TRACK 03 AUDIO",
                '\tTITLE "No index"',
            ]
        )
    )
    assert [track.number for track in sheet.tracks] == [2]
    assert sheet.tracks[0].start_seconds == 5.0


def test_other_commands_are_ignored() -> None:
    sheet = parse_cue(
        _cue(
            [
                "CATALOG 0123456789012",
                "REM GENRE Garage",
                "TRACK 01 AUDIO",
                "\tISRC USABC1234567",
                "\tFLAGS DCP",
                "\tINDEX 01 00:00:00",
            ]
        )
    )
    assert len(sheet.tracks) == 1


def test_no_track_is_an_error() -> None:
    with pytest.raises(CueError):
        parse_cue(_cue(['TITLE "Empty"', 'FILE "a.wav" WAVE']))


def test_oversized_data_is_an_error() -> None:
    with pytest.raises(CueError):
        parse_cue(b"x" * (MAX_BYTES + 1))


def test_more_than_999_tracks_is_an_error_and_999_is_accepted() -> None:
    track_lines = [f"TRACK {n:02d} AUDIO\r\nINDEX 01 00:00:00" for n in range(1, MAX_TRACKS + 1)]
    sheet = parse_cue(_cue(track_lines))
    assert len(sheet.tracks) == MAX_TRACKS

    too_many = [*track_lines, "TRACK 1000 AUDIO", "INDEX 01 00:00:00"]
    with pytest.raises(CueError):
        parse_cue(_cue(too_many))


def test_unterminated_quote_is_an_error() -> None:
    with pytest.raises(CueError):
        parse_cue(_cue(['TITLE "broken', "TRACK 01 AUDIO", "INDEX 01 00:00:00"]))


def test_track_line_without_a_number_is_an_error() -> None:
    with pytest.raises(CueError):
        parse_cue(_cue(["TRACK", "INDEX 01 00:00:00"]))
