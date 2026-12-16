"""The rekordbox.xml document of MTEE: the bytes Rekordbox imports, MTEE's playlists in a folder.

Pure: bytes in, bytes out. The file itself is written by ``export``. The layout follows
Rekordbox's own export: a ``COLLECTION`` of tracks, and under ``PLAYLISTS`` the folder
``ROOT > MTEE`` that holds one playlist node per exported MTEE playlist. A file that MTEE did not
make is never changed.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import quote

ROOT_NODE = "ROOT"
FOLDER_NODE = "MTEE"
PRODUCT_NAME = "MTEE"
DECLARATION = b'<?xml version="1.0" encoding="UTF-8"?>\n'


class ForeignXmlError(ValueError):
    """The existing file was not made by MTEE, or it is not a readable Rekordbox XML.

    MTEE leaves such a file alone: the user chooses another file.
    """

    readable = True


@dataclass(frozen=True, slots=True)
class ExportTrack:
    """One playlist entry written to the file: a local file and the tags Rekordbox shows."""

    path: str
    title: str
    artist: str
    album: str
    genre: str
    duration_seconds: int


def location_of(path: str) -> str:
    """The ``Location`` of a local file: ``file://localhost/C:/a%20b/c.mp3``.

    Backslashes become forward slashes; every character outside the path syntax is percent-encoded.
    """
    posix = path.replace("\\", "/").removeprefix("/")
    return "file://localhost/" + quote(posix, safe="/:")


def build_document(
    existing: bytes | None,
    playlist_id: str,
    playlist_name: str,
    tracks: Sequence[ExportTrack],
    previous_node_name: str | None,
    plugin_version: str,
) -> bytes:
    """The whole rekordbox.xml after exporting one playlist.

    ``existing`` is the file as it is now, or None for a new file. ``playlist_id`` is the MTEE
    identifier: the file keeps only node names, the identifiers live in the plugin's table, so it is
    not written. The node named ``previous_node_name`` (the playlist's old name) and any node with
    ``playlist_name`` are replaced by the new node: a playlist name that is already in the MTEE
    folder is replaced. The other playlist nodes of the folder are kept, with their tracks. The
    collection holds only the tracks that a playlist references, once each (by ``Location``), with
    identifiers 1..n; every playlist's keys are rewritten to match.

    Raises ``ForeignXmlError`` when ``existing`` is not an MTEE file.
    """
    del playlist_id  # the file keeps node names only; see the docstring
    collection: dict[str, dict[str, str]] = {}
    kept: list[tuple[str, list[str]]] = []
    if existing is not None:
        root = _parse_mtee(existing)
        old_tracks = _old_tracks(root)
        for name, keys in _kept_playlists(root, previous_node_name, playlist_name):
            locations: list[str] = []
            for key in keys:
                if key not in old_tracks:
                    continue
                location, attributes = old_tracks[key]
                collection.setdefault(location, attributes)
                locations.append(location)
            kept.append((name, locations))

    new_locations: list[str] = []
    for track in tracks:
        location = location_of(track.path)
        collection[location] = _attributes(track)
        new_locations.append(location)
    kept.append((playlist_name, new_locations))

    identifiers = {location: str(number) for number, location in enumerate(collection, start=1)}
    root = ET.Element("DJ_PLAYLISTS", {"Version": "1.0.0"})
    ET.SubElement(
        root,
        "PRODUCT",
        {"Name": PRODUCT_NAME, "Version": plugin_version, "Company": PRODUCT_NAME},
    )
    tracks_element = ET.SubElement(root, "COLLECTION", {"Entries": str(len(collection))})
    for location, attributes in collection.items():
        ET.SubElement(tracks_element, "TRACK", {"TrackID": identifiers[location], **attributes})

    playlists = ET.SubElement(root, "PLAYLISTS")
    top = ET.SubElement(playlists, "NODE", {"Type": "0", "Name": ROOT_NODE, "Count": "1"})
    folder = ET.SubElement(top, "NODE", {"Type": "0", "Name": FOLDER_NODE, "Count": "0"})
    for name, locations in kept:
        node = ET.SubElement(
            folder,
            "NODE",
            {"Name": name, "Type": "1", "KeyType": "0", "Entries": str(len(locations))},
        )
        for location in locations:
            ET.SubElement(node, "TRACK", {"Key": identifiers[location]})
    folder.set("Count", str(len(kept)))

    ET.indent(root, space=" ")
    body = ET.tostring(root, encoding="unicode")
    return DECLARATION + body.encode("utf-8") + b"\n"


def _parse_mtee(existing: bytes) -> ET.Element:
    """The root of a file MTEE made; ``ForeignXmlError`` for anything else."""
    try:
        root = ET.fromstring(existing)
    except ET.ParseError as error:
        raise ForeignXmlError(
            "The chosen XML file is not a readable Rekordbox file, so MTEE will not change it. "
            "Choose another file in Settings."
        ) from error
    product = root.find("PRODUCT")
    if root.tag != "DJ_PLAYLISTS" or product is None or product.get("Name") != PRODUCT_NAME:
        raise ForeignXmlError(
            "The chosen XML file was not made by MTEE (it may be Rekordbox's own file), so MTEE "
            "will not change it. Choose another file in Settings."
        )
    return root


def _old_tracks(root: ET.Element) -> dict[str, tuple[str, dict[str, str]]]:
    """Each track of the existing collection: its identifier, its ``Location`` and attributes."""
    tracks: dict[str, tuple[str, dict[str, str]]] = {}
    collection = root.find("COLLECTION")
    if collection is None:
        return tracks
    for element in collection.findall("TRACK"):
        identifier = element.get("TrackID", "")
        location = element.get("Location", "")
        if not identifier or not location:
            continue
        attributes = {key: value for key, value in element.attrib.items() if key != "TrackID"}
        tracks[identifier] = (location, attributes)
    return tracks


def _kept_playlists(
    root: ET.Element, previous_node_name: str | None, playlist_name: str
) -> list[tuple[str, list[str]]]:
    """The playlist nodes of the MTEE folder that stay: (name, track keys), in file order."""
    replaced = {name for name in (previous_node_name, playlist_name) if name}
    folder = _mtee_folder(root)
    if folder is None:
        return []
    kept: list[tuple[str, list[str]]] = []
    for node in folder.findall("NODE"):
        name = node.get("Name", "")
        if node.get("Type") != "1" or name in replaced:
            continue
        kept.append((name, [track.get("Key", "") for track in node.findall("TRACK")]))
    return kept


def _mtee_folder(root: ET.Element) -> ET.Element | None:
    playlists = root.find("PLAYLISTS")
    if playlists is None:
        return None
    for top in playlists.findall("NODE"):
        if top.get("Name") != ROOT_NODE:
            continue
        for folder in top.findall("NODE"):
            if folder.get("Name") == FOLDER_NODE:
                return folder
    return None


def _attributes(track: ExportTrack) -> dict[str, str]:
    return {
        "Name": track.title,
        "Artist": track.artist,
        "Album": track.album,
        "Genre": track.genre,
        "TotalTime": str(int(track.duration_seconds)),
        "Location": location_of(track.path),
    }
