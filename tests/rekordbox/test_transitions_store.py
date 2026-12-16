"""The saved transitions and their groups, over a real Database in ``tmp_path``.

The core migrations, then the plugin's own, are applied as the loader applies them. Nothing here
touches Qt or the library.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock

import pytest

from mtee.persistence.database import Database, discover_migrations  # pyright: ignore[reportMissingImports]
from mtee.plugins.api import LibraryAccess, PluginContext  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.transitions import (  # pyright: ignore[reportMissingImports]
    SAVED_GROUP_ID,
    TransitionStore,
)

PLUGIN_ID = "rekordbox"
MIGRATIONS = Path(__file__).resolve().parents[2] / "plugins" / "rekordbox" / "migrations"


@pytest.fixture
def store(tmp_path: Path) -> TransitionStore:
    database = Database(tmp_path / "mtee.sqlite3")
    database.migrate()
    database.migrate_plugin(PLUGIN_ID, discover_migrations(MIGRATIONS))
    context = PluginContext(
        plugin_id=PLUGIN_ID,
        database=database,
        library=cast(LibraryAccess, MagicMock()),
        playlists=MagicMock(),
        jobs=MagicMock(),
        files=MagicMock(),
        settings=MagicMock(),
        base_dir=tmp_path / "plugin-data" / PLUGIN_ID,
        notify=lambda text: None,
        log=logging.getLogger("tests.rekordbox"),
    )
    return TransitionStore(context)


def _save(store: TransitionStore, position: float, note: str = "", track: str = "t1") -> str:
    return store.save(track, position, "Song A", "Artist A", "Song B", "Artist B", note)


def _ids(store: TransitionStore, group_id: str) -> list[str]:
    return [transition.id for transition in store.list_group(group_id)]


def test_fixed_group_exists_first_and_empty_after_migration(store: TransitionStore) -> None:
    groups = store.groups()
    assert [(group.id, group.name, group.fixed, group.count) for group in groups] == [
        (SAVED_GROUP_ID, "Saved transitions", True, 0)
    ]


def test_save_stores_every_field_and_returns_an_id(store: TransitionStore) -> None:
    transition_id = store.save("track-1", 760.5, "A", "Art", "B", "Bart", "  nice drop  ")
    transition = store.get(transition_id)
    assert transition is not None
    assert transition.id == transition_id
    assert transition.track_id == "track-1"
    assert transition.position_seconds == 760.5
    assert (transition.from_title, transition.from_artist) == ("A", "Art")
    assert (transition.to_title, transition.to_artist) == ("B", "Bart")
    assert transition.note == "nice drop"
    assert transition.created_at
    assert len(transition_id) == 36


def test_save_puts_the_transition_in_saved_newest_first(store: TransitionStore) -> None:
    first = _save(store, 10)
    second = _save(store, 20)
    third = _save(store, 30)
    assert _ids(store, SAVED_GROUP_ID) == [third, second, first]


def test_saved_count_follows_saves(store: TransitionStore) -> None:
    _save(store, 1)
    _save(store, 2)
    saved = store.groups()[0]
    assert saved.count == 2


def test_get_unknown_returns_none(store: TransitionStore) -> None:
    assert store.get("missing") is None


def test_save_refuses_a_negative_or_non_finite_position(store: TransitionStore) -> None:
    with pytest.raises(ValueError):
        _save(store, -1)
    with pytest.raises(ValueError):
        _save(store, float("nan"))
    with pytest.raises(ValueError):
        _save(store, float("inf"))
    assert store.list_group(SAVED_GROUP_ID) == []


def test_save_refuses_a_note_over_2000_characters(store: TransitionStore) -> None:
    with pytest.raises(ValueError):
        _save(store, 1, note="x" * 2001)
    assert store.list_group(SAVED_GROUP_ID) == []


def test_list_group_orders_by_position_and_unknown_group_raises(store: TransitionStore) -> None:
    first = _save(store, 10)
    second = _save(store, 20)
    assert [transition.position_seconds for transition in store.list_group(SAVED_GROUP_ID)] == [
        20.0,
        10.0,
    ]
    assert _ids(store, SAVED_GROUP_ID) == [second, first]
    with pytest.raises(LookupError):
        store.list_group("nope")


def test_create_group_strips_appends_and_lists_after_saved(store: TransitionStore) -> None:
    ukg = store.create_group("  UKG transitions  ")
    jump = store.create_group("Jump up")
    groups = store.groups()
    assert [group.name for group in groups] == ["Saved transitions", "UKG transitions", "Jump up"]
    assert [group.fixed for group in groups] == [True, False, False]
    assert groups[1].id == ukg
    assert groups[2].id == jump


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_create_group_refuses_an_empty_or_long_name(store: TransitionStore, name: str) -> None:
    with pytest.raises(ValueError):
        store.create_group(name)
    assert len(store.groups()) == 1


def test_create_group_refuses_a_duplicate_name_case_insensitively(store: TransitionStore) -> None:
    store.create_group("UKG")
    with pytest.raises(ValueError):
        store.create_group("  ukg ")
    with pytest.raises(ValueError):
        store.create_group("saved TRANSITIONS")
    assert len(store.groups()) == 2


def test_rename_group_changes_the_name_and_refuses_the_fixed_group(store: TransitionStore) -> None:
    group = store.create_group("Old")
    store.rename_group(group, "  New  ")
    assert [item.name for item in store.groups()][1] == "New"
    with pytest.raises(ValueError):
        store.rename_group(SAVED_GROUP_ID, "Other")
    assert store.groups()[0].name == "Saved transitions"


def test_rename_group_refuses_a_name_another_group_has(store: TransitionStore) -> None:
    store.create_group("One")
    two = store.create_group("Two")
    with pytest.raises(ValueError):
        store.rename_group(two, "one")
    store.rename_group(two, "two")  # its own name, case changed: allowed
    assert store.groups()[2].name == "two"


def test_rename_unknown_group_raises(store: TransitionStore) -> None:
    with pytest.raises(LookupError):
        store.rename_group("nope", "x")


def test_delete_group_keeps_its_transitions_in_saved(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    transition_id = _save(store, 5)
    store.add_to_group(transition_id, group)
    store.delete_group(group)
    assert [item.id for item in store.groups()] == [SAVED_GROUP_ID]
    assert _ids(store, SAVED_GROUP_ID) == [transition_id]
    assert store.get(transition_id) is not None


def test_delete_group_refuses_the_fixed_group(store: TransitionStore) -> None:
    transition_id = _save(store, 5)
    with pytest.raises(ValueError):
        store.delete_group(SAVED_GROUP_ID)
    assert _ids(store, SAVED_GROUP_ID) == [transition_id]


def test_add_to_group_appends_and_is_a_noop_when_present(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    first = _save(store, 1)
    second = _save(store, 2)
    store.add_to_group(first, group)
    store.add_to_group(second, group)
    store.add_to_group(first, group)
    assert _ids(store, group) == [first, second]
    assert store.groups()[1].count == 2


def test_a_transition_can_be_in_several_groups(store: TransitionStore) -> None:
    one = store.create_group("One")
    two = store.create_group("Two")
    transition_id = _save(store, 1)
    store.add_to_group(transition_id, one)
    store.add_to_group(transition_id, two)
    counts = {group.name: group.count for group in store.groups()}
    assert counts == {"Saved transitions": 1, "One": 1, "Two": 1}


def test_add_to_group_unknown_ids_raise(store: TransitionStore) -> None:
    transition_id = _save(store, 1)
    group = store.create_group("G")
    with pytest.raises(LookupError):
        store.add_to_group("missing", group)
    with pytest.raises(LookupError):
        store.add_to_group(transition_id, "missing")


def test_remove_from_other_group_only_unlinks(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    transition_id = _save(store, 1)
    store.add_to_group(transition_id, group)
    store.remove_from_group(transition_id, group)
    assert _ids(store, group) == []
    assert _ids(store, SAVED_GROUP_ID) == [transition_id]
    assert store.get(transition_id) is not None


def test_remove_from_saved_deletes_the_transition_everywhere(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    transition_id = _save(store, 1)
    other = _save(store, 2)
    store.add_to_group(transition_id, group)
    store.remove_from_group(transition_id, SAVED_GROUP_ID)
    assert store.get(transition_id) is None
    assert _ids(store, group) == []
    assert _ids(store, SAVED_GROUP_ID) == [other]


def test_remove_from_a_group_not_containing_it_is_a_noop(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    transition_id = _save(store, 1)
    store.remove_from_group(transition_id, group)
    assert _ids(store, SAVED_GROUP_ID) == [transition_id]


def test_delete_removes_from_every_group(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    transition_id = _save(store, 1)
    store.add_to_group(transition_id, group)
    store.delete(transition_id)
    assert store.get(transition_id) is None
    assert {item.id: item.count for item in store.groups()} == {
        SAVED_GROUP_ID: 0,
        group: 0,
    }


def test_delete_unknown_raises(store: TransitionStore) -> None:
    with pytest.raises(LookupError):
        store.delete("missing")


def test_set_note_strips_and_replaces(store: TransitionStore) -> None:
    transition_id = _save(store, 1, note="first")
    store.set_note(transition_id, "  second \n")
    transition = store.get(transition_id)
    assert transition is not None
    assert transition.note == "second"
    store.set_note(transition_id, "   ")
    transition = store.get(transition_id)
    assert transition is not None
    assert transition.note == ""


def test_set_note_refuses_a_long_note_and_keeps_the_old_one(store: TransitionStore) -> None:
    transition_id = _save(store, 1, note="kept")
    with pytest.raises(ValueError):
        store.set_note(transition_id, "x" * 2001)
    transition = store.get(transition_id)
    assert transition is not None
    assert transition.note == "kept"


def test_set_note_unknown_raises(store: TransitionStore) -> None:
    with pytest.raises(LookupError):
        store.set_note("missing", "x")


def test_move_swaps_neighbours_within_the_group(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    a = _save(store, 1)
    b = _save(store, 2)
    c = _save(store, 3)
    for transition_id in (a, b, c):
        store.add_to_group(transition_id, group)
    store.move(b, group, -1)
    assert _ids(store, group) == [b, a, c]
    store.move(b, group, 1)
    assert _ids(store, group) == [a, b, c]


def test_move_is_clamped_at_the_ends(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    a = _save(store, 1)
    b = _save(store, 2)
    store.add_to_group(a, group)
    store.add_to_group(b, group)
    store.move(a, group, -1)
    assert _ids(store, group) == [a, b]
    store.move(a, group, 5)
    assert _ids(store, group) == [b, a]


def test_move_in_saved_reorders_newest_first_list(store: TransitionStore) -> None:
    first = _save(store, 1)
    second = _save(store, 2)
    third = _save(store, 3)
    assert _ids(store, SAVED_GROUP_ID) == [third, second, first]
    store.move(third, SAVED_GROUP_ID, 2)
    assert _ids(store, SAVED_GROUP_ID) == [second, first, third]


def test_move_only_touches_its_group(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    a = _save(store, 1)
    b = _save(store, 2)
    store.add_to_group(a, group)
    store.add_to_group(b, group)
    before = _ids(store, SAVED_GROUP_ID)
    store.move(b, group, -1)
    assert _ids(store, SAVED_GROUP_ID) == before


def test_move_refuses_a_transition_not_in_the_group(store: TransitionStore) -> None:
    group = store.create_group("UKG")
    transition_id = _save(store, 1)
    with pytest.raises(LookupError):
        store.move(transition_id, group, 1)
    with pytest.raises(LookupError):
        store.move("missing", SAVED_GROUP_ID, 1)


def test_removing_a_group_then_creating_one_keeps_group_order(store: TransitionStore) -> None:
    one = store.create_group("One")
    two = store.create_group("Two")
    store.delete_group(one)
    three = store.create_group("Three")
    assert [group.id for group in store.groups()] == [SAVED_GROUP_ID, two, three]
