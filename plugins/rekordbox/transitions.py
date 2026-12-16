"""Saved transitions: a moment of a recording, kept in groups like playlists. No Qt here.

A transition is a time in a recording with the two entries around it (A, then B). Every
transition is in the fixed group ``saved``; a transition can also be in any number of the user's
groups. Removing a transition from ``saved`` deletes it everywhere; from another group it only
unlinks it. The store runs on job threads and on the graphical thread: each call uses the
database connection of its own thread and writes in one transaction.
"""

from __future__ import annotations

import math
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from mtee.plugins.api import PluginContext

SAVED_GROUP_ID = "saved"
SAVED_GROUP_NAME = "Saved transitions"
MAX_GROUP_NAME = 100
MAX_NOTE = 2000


@dataclass(frozen=True)
class Transition:
    """One saved moment: ``position_seconds`` in the recording ``track_id``, with A and B."""

    id: str
    track_id: str
    position_seconds: float
    from_title: str
    from_artist: str
    to_title: str
    to_artist: str
    note: str
    created_at: str


@dataclass(frozen=True)
class Group:
    """A group of transitions; ``fixed`` is True only for ``saved``; ``count`` its transitions."""

    id: str
    name: str
    fixed: bool
    count: int


class TransitionStore:
    """The saved transitions and their groups, over the plugin's own tables.

    Unknown identifiers raise ``LookupError``; a name, note or position that is not allowed
    raises ``ValueError``, and nothing is written in either case.
    """

    def __init__(self, context: PluginContext) -> None:
        self._database = context.database

    def save(
        self,
        track_id: str,
        position_seconds: float,
        from_title: str,
        from_artist: str,
        to_title: str,
        to_artist: str,
        note: str = "",
    ) -> str:
        """Store a transition at the top of ``saved`` (newest first) and return its identifier."""
        seconds = _seconds(position_seconds)
        text = _note(note)
        transition_id = str(uuid.uuid4())
        with self._database.transaction() as connection:
            _require_group(connection, SAVED_GROUP_ID)
            connection.execute(
                "INSERT INTO rekordbox_transition (id, track_id, position_seconds, from_title, "
                "from_artist, to_title, to_artist, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    transition_id,
                    track_id,
                    seconds,
                    from_title,
                    from_artist,
                    to_title,
                    to_artist,
                    text,
                    datetime.now(UTC).isoformat(timespec="seconds"),
                ),
            )
            connection.execute(
                "INSERT INTO rekordbox_group_item (group_id, transition_id, position) "
                "VALUES (?, ?, ?)",
                (SAVED_GROUP_ID, transition_id, _edge_position(connection, SAVED_GROUP_ID, True)),
            )
        return transition_id

    def get(self, transition_id: str) -> Transition | None:
        """The transition with this identifier, or None."""
        row = (
            self._database.connection()
            .execute("SELECT * FROM rekordbox_transition WHERE id = ?", (transition_id,))
            .fetchone()
        )
        return None if row is None else _transition(row)

    def list_group(self, group_id: str) -> list[Transition]:
        """The transitions of a group, in the group's order. ``LookupError`` for no such group."""
        connection = self._database.connection()
        _require_group(connection, group_id)
        rows = connection.execute(
            "SELECT t.* FROM rekordbox_group_item AS i "
            "JOIN rekordbox_transition AS t ON t.id = i.transition_id "
            "WHERE i.group_id = ? ORDER BY i.position, t.id",
            (group_id,),
        ).fetchall()
        return [_transition(row) for row in rows]

    def groups(self) -> list[Group]:
        """Every group: the fixed one first, then the others in their order."""
        rows = (
            self._database.connection()
            .execute(
                "SELECT g.id, g.name, g.fixed, COUNT(i.transition_id) AS count "
                "FROM rekordbox_transition_group AS g "
                "LEFT JOIN rekordbox_group_item AS i ON i.group_id = g.id "
                "GROUP BY g.id ORDER BY g.fixed DESC, g.position, g.id"
            )
            .fetchall()
        )
        return [
            Group(
                id=str(row["id"]),
                name=str(row["name"]),
                fixed=bool(row["fixed"]),
                count=int(row["count"]),
            )
            for row in rows
        ]

    def group_memberships(self, group_id: str) -> dict[str, list[str]]:
        """For each transition of a group, every group identifier it is in (the group included).

        One query for the whole page. ``LookupError`` for no such group.
        """
        connection = self._database.connection()
        _require_group(connection, group_id)
        rows = connection.execute(
            "SELECT i.transition_id, i.group_id FROM rekordbox_group_item AS i "
            "WHERE i.transition_id IN "
            "(SELECT transition_id FROM rekordbox_group_item WHERE group_id = ?) "
            "ORDER BY i.transition_id, i.group_id",
            (group_id,),
        ).fetchall()
        memberships: dict[str, list[str]] = {}
        for row in rows:
            memberships.setdefault(str(row["transition_id"]), []).append(str(row["group_id"]))
        return memberships

    def create_group(self, name: str) -> str:
        """Create a group at the end of the list and return its identifier."""
        text = _group_name(name)
        group_id = str(uuid.uuid4())
        with self._database.transaction() as connection:
            _refuse_duplicate_name(connection, text, except_id=None)
            row = connection.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 AS next FROM rekordbox_transition_group"
            ).fetchone()
            connection.execute(
                "INSERT INTO rekordbox_transition_group (id, name, position, fixed) "
                "VALUES (?, ?, ?, 0)",
                (group_id, text, int(row["next"])),
            )
        return group_id

    def rename_group(self, group_id: str, name: str) -> None:
        """Rename a group. The fixed group cannot be renamed (``ValueError``)."""
        text = _group_name(name)
        with self._database.transaction() as connection:
            row = _require_group(connection, group_id)
            if bool(row["fixed"]):
                raise ValueError("The fixed group cannot be renamed")
            _refuse_duplicate_name(connection, text, except_id=group_id)
            connection.execute(
                "UPDATE rekordbox_transition_group SET name = ? WHERE id = ?", (text, group_id)
            )

    def delete_group(self, group_id: str) -> None:
        """Delete a group and its links. The transitions stay in their other groups, and in
        ``saved``. The fixed group cannot be deleted (``ValueError``)."""
        with self._database.transaction() as connection:
            row = _require_group(connection, group_id)
            if bool(row["fixed"]):
                raise ValueError("The fixed group cannot be deleted")
            connection.execute("DELETE FROM rekordbox_group_item WHERE group_id = ?", (group_id,))
            connection.execute("DELETE FROM rekordbox_transition_group WHERE id = ?", (group_id,))

    def add_to_group(self, transition_id: str, group_id: str) -> None:
        """Append a transition to a group. Nothing changes when it is already there."""
        with self._database.transaction() as connection:
            _require_transition(connection, transition_id)
            _require_group(connection, group_id)
            if _is_in_group(connection, transition_id, group_id):
                return
            connection.execute(
                "INSERT INTO rekordbox_group_item (group_id, transition_id, position) "
                "VALUES (?, ?, ?)",
                (group_id, transition_id, _edge_position(connection, group_id, False)),
            )

    def remove_from_group(self, transition_id: str, group_id: str) -> None:
        """Unlink a transition from a group. In ``saved`` it deletes the transition everywhere."""
        with self._database.transaction() as connection:
            _require_transition(connection, transition_id)
            row = _require_group(connection, group_id)
            if bool(row["fixed"]):
                _delete_transition(connection, transition_id)
                return
            connection.execute(
                "DELETE FROM rekordbox_group_item WHERE group_id = ? AND transition_id = ?",
                (group_id, transition_id),
            )

    def delete(self, transition_id: str) -> None:
        """Delete a transition from every group."""
        with self._database.transaction() as connection:
            _require_transition(connection, transition_id)
            _delete_transition(connection, transition_id)

    def set_note(self, transition_id: str, note: str) -> None:
        """Set the note of a transition (stripped; an empty note removes it)."""
        text = _note(note)
        with self._database.transaction() as connection:
            _require_transition(connection, transition_id)
            connection.execute(
                "UPDATE rekordbox_transition SET note = ? WHERE id = ?", (text, transition_id)
            )

    def move(self, transition_id: str, group_id: str, delta: int) -> None:
        """Move a transition ``delta`` places within a group, clamped to the ends of the list.

        The group's positions are then renumbered 0..n-1 in the new order.
        """
        with self._database.transaction() as connection:
            _require_transition(connection, transition_id)
            _require_group(connection, group_id)
            rows = connection.execute(
                "SELECT transition_id FROM rekordbox_group_item WHERE group_id = ? "
                "ORDER BY position, transition_id",
                (group_id,),
            ).fetchall()
            order = [str(row["transition_id"]) for row in rows]
            if transition_id not in order:
                raise LookupError(f"Transition {transition_id} is not in group {group_id}")
            current = order.index(transition_id)
            target = min(max(current + int(delta), 0), len(order) - 1)
            if target == current:
                return
            order.pop(current)
            order.insert(target, transition_id)
            connection.executemany(
                "UPDATE rekordbox_group_item SET position = ? "
                "WHERE group_id = ? AND transition_id = ?",
                [(position, group_id, item) for position, item in enumerate(order)],
            )


def _transition(row: sqlite3.Row) -> Transition:
    return Transition(
        id=str(row["id"]),
        track_id=str(row["track_id"]),
        position_seconds=float(row["position_seconds"]),
        from_title=str(row["from_title"]),
        from_artist=str(row["from_artist"]),
        to_title=str(row["to_title"]),
        to_artist=str(row["to_artist"]),
        note=str(row["note"]),
        created_at=str(row["created_at"]),
    )


def _seconds(value: Any) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("A transition needs a position of zero seconds or more")
    return seconds


def _note(text: str) -> str:
    stripped = text.strip()
    if len(stripped) > MAX_NOTE:
        raise ValueError(f"A note holds at most {MAX_NOTE} characters")
    return stripped


def _group_name(text: str) -> str:
    stripped = text.strip()
    if not stripped:
        raise ValueError("A group needs a name")
    if len(stripped) > MAX_GROUP_NAME:
        raise ValueError(f"A group name holds at most {MAX_GROUP_NAME} characters")
    return stripped


def _require_group(connection: sqlite3.Connection, group_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT id, name, fixed FROM rekordbox_transition_group WHERE id = ?", (group_id,)
    ).fetchone()
    if row is None:
        raise LookupError(f"No group {group_id}")
    return row


def _require_transition(connection: sqlite3.Connection, transition_id: str) -> None:
    row = connection.execute(
        "SELECT id FROM rekordbox_transition WHERE id = ?", (transition_id,)
    ).fetchone()
    if row is None:
        raise LookupError(f"No transition {transition_id}")


def _is_in_group(connection: sqlite3.Connection, transition_id: str, group_id: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM rekordbox_group_item WHERE group_id = ? AND transition_id = ?",
        (group_id, transition_id),
    ).fetchone()
    return row is not None


def _refuse_duplicate_name(
    connection: sqlite3.Connection, name: str, except_id: str | None
) -> None:
    """Refuse a name that another group already has, case-insensitively."""
    folded = name.casefold()
    for row in connection.execute("SELECT id, name FROM rekordbox_transition_group"):
        if str(row["id"]) != except_id and str(row["name"]).casefold() == folded:
            raise ValueError(f"A group named {name!r} already exists")


def _edge_position(connection: sqlite3.Connection, group_id: str, top: bool) -> int:
    """A position before the first item (``top``) or after the last one of a group."""
    row = connection.execute(
        "SELECT MIN(position) AS low, MAX(position) AS high FROM rekordbox_group_item "
        "WHERE group_id = ?",
        (group_id,),
    ).fetchone()
    if top:
        return 0 if row["low"] is None else int(row["low"]) - 1
    return 0 if row["high"] is None else int(row["high"]) + 1


def _delete_transition(connection: sqlite3.Connection, transition_id: str) -> None:
    connection.execute("DELETE FROM rekordbox_group_item WHERE transition_id = ?", (transition_id,))
    connection.execute("DELETE FROM rekordbox_transition WHERE id = ?", (transition_id,))
