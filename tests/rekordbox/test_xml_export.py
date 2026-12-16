"""The rekordbox.xml document: structure, Location encoding, merge, rename, dedup and refusal.

Every result is parsed back with ``ElementTree``; nothing here touches a file.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Sequence
from urllib.parse import unquote

import pytest

from mtee.plugins.rekordbox.xml_export import (  # pyright: ignore[reportMissingImports]
    ExportTrack,
    ForeignXmlError,
    build_document,
    location_of,
)

VERSION = "0.1.0"


def _track(name: str, folder: str = "C:/Music/store", title: str | None = None) -> ExportTrack:
    return ExportTrack(
        path=f"{folder}/{name}.mp3",
        title=title or name,
        artist="MPH",
        album="Album",
        genre="",
        duration_seconds=212,
    )


def _parse(data: bytes) -> ET.Element:
    assert data.startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n')
    return ET.fromstring(data)


def _collection(root: ET.Element) -> dict[str, dict[str, str]]:
    """TrackID -> attributes of every TRACK of the collection."""
    collection = root.find("COLLECTION")
    assert collection is not None
    return {
        element.get("TrackID", ""): dict(element.attrib) for element in collection.findall("TRACK")
    }


def _folder(root: ET.Element) -> ET.Element:
    playlists = root.find("PLAYLISTS")
    assert playlists is not None
    top = playlists.findall("NODE")
    assert [node.get("Name") for node in top] == ["ROOT"]
    assert top[0].get("Type") == "0" and top[0].get("Count") == "1"
    folders = top[0].findall("NODE")
    assert [node.get("Name") for node in folders] == ["MTEE"]
    return folders[0]


def _playlists(root: ET.Element) -> dict[str, list[str]]:
    """Playlist name -> the TrackIDs of its entries, in order, for the MTEE folder."""
    folder = _folder(root)
    result: dict[str, list[str]] = {}
    for node in folder.findall("NODE"):
        assert node.get("Type") == "1" and node.get("KeyType") == "0"
        keys = [track.get("Key", "") for track in node.findall("TRACK")]
        assert node.get("Entries") == str(len(keys))
        result[node.get("Name", "")] = keys
    assert folder.get("Count") == str(len(result))
    return result


def _assert_consistent(root: ET.Element) -> None:
    """Every key refers to a collection track, the collection is numbered 1..n, and the counts
    are right."""
    collection = _collection(root)
    assert sorted(collection, key=int) == [str(n) for n in range(1, len(collection) + 1)]
    count = root.find("COLLECTION")
    assert count is not None and count.get("Entries") == str(len(collection))
    for keys in _playlists(root).values():
        assert all(key in collection for key in keys)


def _build(
    existing: bytes | None,
    name: str,
    tracks: Sequence[ExportTrack],
    previous_node_name: str | None = None,
) -> bytes:
    return build_document(existing, f"id-{name}", name, tracks, previous_node_name, VERSION)


# ---------------------------------------------------------------- Location


def test_location_of_a_windows_path_uses_forward_slashes_and_encodes_the_name() -> None:
    assert location_of("C:\\Music\\a b\\c.mp3") == "file://localhost/C:/Music/a%20b/c.mp3"


@pytest.mark.parametrize(
    "path",
    [
        "C:/Music/caf\u00e9 #1 100%.mp3",
        "C:/Music/a b/tr\u00e8s & co.flac",
        "C:/Music/d\u00e9j\u00e0 vu?.wav",
    ],
)
def test_location_round_trips_spaces_accents_hash_and_percent(path: str) -> None:
    location = location_of(path)

    assert location.startswith("file://localhost/C:/")
    assert unquote(location.removeprefix("file://localhost/")) == path
    assert " " not in location and "#" not in location


def test_location_encodes_accented_and_special_characters() -> None:
    assert (
        location_of("C:\\Music\\caf\u00e9 #1 100%.mp3")
        == "file://localhost/C:/Music/caf%C3%A9%20%231%20100%25.mp3"
    )


# ---------------------------------------------------------------- new document


def test_new_document_has_the_rekordbox_layout() -> None:
    data = _build(None, "Warm-up", [_track("one"), _track("two")], None)

    root = _parse(data)

    assert root.tag == "DJ_PLAYLISTS" and root.get("Version") == "1.0.0"
    product = root.find("PRODUCT")
    assert product is not None
    assert product.attrib == {"Name": "MTEE", "Version": VERSION, "Company": "MTEE"}
    collection = _collection(root)
    assert list(collection) == ["1", "2"]
    first = collection["1"]
    assert first["Name"] == "one" and first["Artist"] == "MPH" and first["Album"] == "Album"
    assert first["Genre"] == "" and first["TotalTime"] == "212"
    assert first["Location"] == "file://localhost/C:/Music/store/one.mp3"
    assert _playlists(root) == {"Warm-up": ["1", "2"]}
    _assert_consistent(root)


def test_total_time_is_whole_seconds() -> None:
    track = ExportTrack("C:/a.mp3", "a", "", "", "", 3885)

    root = _parse(_build(None, "P", [track]))

    assert _collection(root)["1"]["TotalTime"] == "3885"


def test_a_track_twice_in_one_playlist_is_one_collection_entry_with_two_keys() -> None:
    tracks = [_track("one"), _track("two"), _track("one")]

    root = _parse(_build(None, "P", tracks))

    assert len(_collection(root)) == 2
    assert _playlists(root)["P"] == ["1", "2", "1"]
    _assert_consistent(root)


# ---------------------------------------------------------------- merge


def test_second_playlist_is_added_and_the_first_is_kept() -> None:
    first = _build(None, "A", [_track("one"), _track("two")])

    root = _parse(_build(first, "B", [_track("three")]))

    assert _playlists(root) == {"A": ["1", "2"], "B": ["3"]}
    assert len(_collection(root)) == 3
    _assert_consistent(root)


def test_kept_playlist_keys_are_rewritten_when_ids_change() -> None:
    # A references "two" as 2; B adds "one" as a new, first track, so A's keys must move.
    first = _build(None, "A", [_track("two")])
    root = _parse(_build(first, "B", [_track("one"), _track("two")]))

    collection = _collection(root)
    keys_a = _playlists(root)["A"]
    assert [collection[key]["Name"] for key in keys_a] == ["two"]
    keys_b = _playlists(root)["B"]
    assert [collection[key]["Name"] for key in keys_b] == ["one", "two"]
    _assert_consistent(root)


def test_collection_keeps_only_tracks_that_a_playlist_references() -> None:
    first = _build(None, "A", [_track("one"), _track("two")])
    second = _build(first, "A", [_track("three")])

    root = _parse(second)

    assert [attrs["Name"] for attrs in _collection(root).values()] == ["three"]
    _assert_consistent(root)


def test_a_track_shared_by_two_playlists_is_stored_once() -> None:
    first = _build(None, "A", [_track("one")])

    root = _parse(_build(first, "B", [_track("one")]))

    assert len(_collection(root)) == 1
    assert _playlists(root) == {"A": ["1"], "B": ["1"]}
    _assert_consistent(root)


def test_new_metadata_replaces_the_stored_one_of_the_same_file() -> None:
    first = _build(None, "A", [_track("one", title="Old title")])

    root = _parse(_build(first, "B", [_track("one", title="New title")]))

    assert [attrs["Name"] for attrs in _collection(root).values()] == ["New title"]


# ---------------------------------------------------------------- re-export and rename


def test_exporting_the_same_playlist_again_replaces_its_node() -> None:
    first = _build(None, "A", [_track("one"), _track("two")])
    keep = _build(first, "B", [_track("three")])

    root = _parse(_build(keep, "A", [_track("four")]))

    assert _playlists(root) == {"B": ["1"], "A": ["2"]}
    names = {attrs["Name"] for attrs in _collection(root).values()}
    assert names == {"three", "four"}
    _assert_consistent(root)


def test_a_renamed_playlist_replaces_the_node_of_its_previous_name() -> None:
    first = _build(None, "Old name", [_track("one")])
    keep = _build(first, "Other", [_track("two")])

    root = _parse(_build(keep, "New name", [_track("one")], previous_node_name="Old name"))

    assert _playlists(root) == {"Other": ["1"], "New name": ["2"]}
    _assert_consistent(root)


def test_rename_without_previous_name_keeps_the_old_node() -> None:
    first = _build(None, "Old name", [_track("one")])

    root = _parse(_build(first, "New name", [_track("one")], previous_node_name=None))

    assert set(_playlists(root)) == {"Old name", "New name"}


def test_a_name_clash_inside_the_mtee_folder_replaces_the_other_playlist() -> None:
    first = _build(None, "Set", [_track("one")])

    root = _parse(_build(first, "Set", [_track("two")]))

    assert _playlists(root) == {"Set": ["1"]}
    assert [attrs["Name"] for attrs in _collection(root).values()] == ["two"]


# ---------------------------------------------------------------- refusal


def test_a_rekordbox_made_file_is_refused() -> None:
    foreign = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<DJ_PLAYLISTS Version="1.0.0"><PRODUCT Name="rekordbox" Version="6.0.0" '
        b'Company="AlphaTheta"/><COLLECTION Entries="0"/><PLAYLISTS/></DJ_PLAYLISTS>'
    )

    with pytest.raises(ForeignXmlError) as raised:
        _build(foreign, "A", [_track("one")])

    assert getattr(raised.value, "readable", False) is True
    assert "not made by MTEE" in str(raised.value)


def test_a_file_with_another_root_is_refused() -> None:
    with pytest.raises(ForeignXmlError):
        _build(b"<notes><PRODUCT Name='MTEE'/></notes>", "A", [_track("one")])


def test_a_file_without_a_product_is_refused() -> None:
    with pytest.raises(ForeignXmlError):
        _build(b"<DJ_PLAYLISTS Version='1.0.0'/>", "A", [_track("one")])


def test_a_file_that_is_not_xml_is_refused_with_a_readable_message() -> None:
    with pytest.raises(ForeignXmlError) as raised:
        _build(b"not xml at all", "A", [_track("one")])

    assert "not a readable Rekordbox file" in str(raised.value)


def test_an_empty_file_is_refused() -> None:
    with pytest.raises(ForeignXmlError):
        _build(b"", "A", [_track("one")])


def test_a_document_with_no_tracks_is_still_a_valid_empty_playlist() -> None:
    root = _parse(_build(None, "Empty", []))

    assert _playlists(root) == {"Empty": []}
    assert _collection(root) == {}
