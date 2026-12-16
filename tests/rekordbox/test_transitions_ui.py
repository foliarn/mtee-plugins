"""The Transitions pane, the group page and the group dialogs (plan 148, P4 and P5).

A real ``Database`` in ``tmp_path`` with the plugin's migrations; the library, player and jobs are
fakes. The backend is exercised the way QML calls it (positional arguments, the same slots); the
page is loaded with a fake backend that holds two items, one with a note and one without.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast
from unittest.mock import MagicMock

import pytest
from PySide6.QtCore import Q_ARG, Property, QMetaObject, QObject, QPointF, QUrl, Signal, Slot
from PySide6.QtQml import QJSValue, QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem

from mtee.assets import qml_dir  # pyright: ignore[reportMissingImports]
from mtee.persistence.database import Database, discover_migrations  # pyright: ignore[reportMissingImports]
from mtee.plugins.api import (  # pyright: ignore[reportMissingImports]
    LibraryAccess,
    LibraryTrack,
    PluginActivity,
    PluginContext,
    PluginDialog,
    SidebarSection,
    TabAction,
    TabKind,
)
from mtee.plugins.rekordbox import create  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.transitions import SAVED_GROUP_ID, TransitionStore  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.transitions_ui import (  # pyright: ignore[reportMissingImports]
    TAB_KIND,
    TransitionsBackend,
    TransitionsPane,
)

PLUGIN_ID = "rekordbox"
PLUGIN_ROOT = Path(__file__).resolve().parents[2] / "plugins" / "rekordbox"
MIGRATIONS = PLUGIN_ROOT / "migrations"
UI = PLUGIN_ROOT / "ui"


class FakeLibrary:
    def __init__(self) -> None:
        self.by_id: dict[str, LibraryTrack] = {}

    def add(self, track_id: str, title: str) -> None:
        self.by_id[track_id] = LibraryTrack(
            track_id=track_id,
            path=Path(f"{title}.wav"),
            title=title,
            artists=(),
            album="",
            duration_us=0,
            readable=True,
            cover_url=f"image://artwork/{track_id}/1",
        )

    def track_ids(self) -> list[str]:
        return list(self.by_id)

    def tracks(self, track_ids: Sequence[str]) -> list[LibraryTrack]:
        return [self.by_id[item] for item in track_ids if item in self.by_id]

    def roots(self) -> list[Any]:
        return []


class Harness:
    """The pane and its backend over a real database; ``notices`` and ``refreshes`` are recorded."""

    def __init__(self, base: Path) -> None:
        database = Database(base / "mtee.sqlite3")
        database.migrate()
        database.migrate_plugin(PLUGIN_ID, discover_migrations(MIGRATIONS))
        self.library = FakeLibrary()
        self.library.add("rec", "01 FUN IMPRO")
        self.library.add("plain", "Plain")
        self.notices: list[str] = []
        self.refreshes = 0
        self.dialogs: list[tuple[str, str]] = []
        self.played: list[str] = []
        self.revealed: list[str] = []
        self.navigation = MagicMock()
        self.navigation.reveal_track.side_effect = self.reveal
        self.gui_calls: list[Callable[[], None]] = []
        self.context = PluginContext(
            plugin_id=PLUGIN_ID,
            database=database,
            library=cast(LibraryAccess, self.library),
            playlists=MagicMock(),
            jobs=MagicMock(),
            files=MagicMock(),
            settings=MagicMock(),
            base_dir=base / "plugin-data" / PLUGIN_ID,
            notify=self.notices.append,
            log=logging.getLogger("tests.rekordbox.transitions_ui"),
            refresh_ui=self._refresh,
            run_on_gui=self.gui_calls.append,
            open_dialog=lambda dialog_id, ref="": self.dialogs.append((dialog_id, ref)),
            navigation=cast(Any, self.navigation),
        )
        self.pane = TransitionsPane(self.context, jump=self.played.append)
        self.pane.contributions()
        self.backend: TransitionsBackend = self.pane.backend
        self.store = TransitionStore(self.context)

    def reveal(self, track_id: str) -> None:
        """The core's navigation: a track of the library is shown; an unknown one raises."""
        if track_id not in self.library.by_id:
            raise LookupError(track_id)
        self.revealed.append(track_id)

    def _refresh(self) -> None:
        self.refreshes += 1

    def run_gui_calls(self) -> None:
        calls, self.gui_calls = self.gui_calls, []
        for call in calls:
            call()


@pytest.fixture
def harness(tmp_path: Path, qapp: object) -> Harness:
    return Harness(tmp_path / "data")


def _save(
    harness: Harness,
    position: float,
    from_title: str = "",
    to_title: str = "",
    track_id: str = "rec",
    note: str = "",
) -> str:
    return harness.store.save(track_id, position, from_title, "", to_title, "", note)


def _group(harness: Harness, name: str) -> str:
    return harness.store.create_group(name)


# ------------------------------------------------------------------ the backend: reads


def test_saved_items_are_newest_first_with_a_b_titles_and_times(harness: Harness) -> None:
    _save(harness, 544.0, "Intro", "Pushing", note="nice drop")
    _save(harness, 3770.0, "", "Last")

    items = harness.backend.items(SAVED_GROUP_ID)

    assert [item["title"] for item in items] == ["… → Last", "Intro → Pushing"]
    assert [item["subtitleTime"] for item in items] == ["1:02:50", "9:04"]
    assert items[1]["recording"] == "01 FUN IMPRO"
    assert items[1]["note"] == "nice drop"
    assert items[0]["note"] == ""
    assert items[0]["groups"] == [SAVED_GROUP_ID]
    assert items[1]["coverUrl"].startswith("image://artwork/")


def test_an_item_without_a_and_b_shows_the_recording_title(harness: Harness) -> None:
    _save(harness, 760.9, track_id="plain")

    [item] = harness.backend.items(SAVED_GROUP_ID)

    assert item["title"] == "Plain"
    assert item["subtitleTime"] == "12:40"


def test_a_recording_no_longer_in_the_library_is_named_so(harness: Harness) -> None:
    _save(harness, 10.0, track_id="gone")

    [item] = harness.backend.items(SAVED_GROUP_ID)

    assert item["title"] == "Untitled recording"
    assert item["recording"] == "Not in the library"
    assert item["coverUrl"] == ""


def test_items_list_every_group_a_transition_is_in(harness: Harness) -> None:
    ukg = _group(harness, "UKG transitions")
    transition = _save(harness, 100.0, "Intro", "Pushing")
    harness.store.add_to_group(transition, ukg)

    [item] = harness.backend.items(SAVED_GROUP_ID)

    assert sorted(item["groups"]) == sorted([SAVED_GROUP_ID, ukg])


def test_items_of_an_unknown_group_are_empty(harness: Harness) -> None:
    assert harness.backend.items("no-such-group") == []


def test_groups_property_lists_the_fixed_group_first_with_counts(harness: Harness) -> None:
    _group(harness, "Jump up")
    _save(harness, 10.0)

    groups = harness.backend.groups

    assert [(group["name"], group["fixed"], group["count"]) for group in groups] == [
        ("Saved transitions", True, 1),
        ("Jump up", False, 0),
    ]


def test_group_name_of_a_group_and_of_nothing(harness: Harness) -> None:
    ukg = _group(harness, "UKG transitions")

    assert harness.backend.groupName(ukg) == "UKG transitions"
    assert harness.backend.groupName("no-such-group") == ""


# ------------------------------------------------------------------ the backend: groups


def test_creating_a_group_refreshes_the_rows_and_the_pages(harness: Harness) -> None:
    signalled: list[int] = []
    harness.backend.changed.connect(lambda: signalled.append(1))

    error = harness.backend.createGroup("Jump up")

    assert error == ""
    assert [row["name"] for row in harness.pane.rows.rows()] == ["Saved transitions", "Jump up"]
    assert signalled == [1]
    assert harness.refreshes >= 1


def test_creating_a_group_refuses_an_empty_or_duplicate_name_inline(harness: Harness) -> None:
    before = harness.pane.rows.rows()

    assert harness.backend.createGroup("  ") == "A group needs a name"
    duplicate = harness.backend.createGroup("saved transitions")

    assert duplicate.startswith("A group named")
    assert harness.pane.rows.rows() == before


def test_the_fixed_group_cannot_be_renamed_or_deleted(harness: Harness) -> None:
    assert harness.backend.renameGroup(SAVED_GROUP_ID, "Mine") == (
        "The fixed group cannot be renamed"
    )
    assert harness.backend.deleteGroup(SAVED_GROUP_ID) == "The fixed group cannot be deleted"
    assert [group.name for group in harness.store.groups()] == ["Saved transitions"]


def test_a_user_group_can_be_renamed(harness: Harness) -> None:
    ukg = _group(harness, "UKG")

    assert harness.backend.renameGroup(ukg, "UKG transitions") == ""

    assert harness.backend.groupName(ukg) == "UKG transitions"
    assert [row["name"] for row in harness.pane.rows.rows()] == [
        "Saved transitions",
        "UKG transitions",
    ]


def test_deleting_a_user_group_keeps_its_transitions_in_saved(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0)
    harness.store.add_to_group(transition, ukg)

    assert harness.backend.deleteGroup(ukg) == ""

    assert [item["id"] for item in harness.backend.items(SAVED_GROUP_ID)] == [transition]
    assert [row["id"] for row in harness.pane.rows.rows()] == [SAVED_GROUP_ID]


# ------------------------------------------------------------------ the backend: transitions


def test_jump_hands_the_transition_to_the_pane(harness: Harness) -> None:
    transition = _save(harness, 10.0)

    harness.backend.jump(transition)

    assert harness.played == [transition]


def test_set_note_saves_and_an_empty_note_removes_it(harness: Harness) -> None:
    transition = _save(harness, 10.0)

    harness.backend.setNote(transition, "  big drop  ")
    assert harness.backend.items(SAVED_GROUP_ID)[0]["note"] == "big drop"

    harness.backend.setNote(transition, "")
    assert harness.backend.items(SAVED_GROUP_ID)[0]["note"] == ""


def test_move_reorders_the_items_of_a_group(harness: Harness) -> None:
    first = _save(harness, 10.0)
    second = _save(harness, 20.0)

    harness.backend.move(second, SAVED_GROUP_ID, 1)

    assert [item["id"] for item in harness.backend.items(SAVED_GROUP_ID)] == [first, second]


def test_add_and_remove_from_a_user_group(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0)

    harness.backend.addToGroup(transition, ukg)
    assert [item["id"] for item in harness.backend.items(ukg)] == [transition]

    harness.backend.removeFromGroup(transition, ukg)
    assert harness.backend.items(ukg) == []
    assert [item["id"] for item in harness.backend.items(SAVED_GROUP_ID)] == [transition]


def test_removing_from_saved_deletes_the_transition_everywhere(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0)
    harness.store.add_to_group(transition, ukg)

    harness.backend.removeFromGroup(transition, SAVED_GROUP_ID)

    assert harness.store.get(transition) is None
    assert harness.backend.items(ukg) == []


def test_delete_removes_the_transition_from_every_group(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0)
    harness.store.add_to_group(transition, ukg)

    harness.backend.delete(transition)

    assert harness.store.get(transition) is None
    assert harness.backend.items(ukg) == []


def test_a_refused_change_is_notified_and_changes_nothing(harness: Harness) -> None:
    harness.backend.setNote("no-such-transition", "x")

    assert harness.notices == ["No transition no-such-transition"]


# ------------------------------------------------------------------ the pane and its contributions


def test_the_pane_rows_are_the_groups_with_the_fixed_one_first(harness: Harness) -> None:
    harness.backend.createGroup("Jump up")

    rows = harness.pane.rows.rows()

    assert rows == [
        {"id": SAVED_GROUP_ID, "name": "Saved transitions", "count": "0", "icon": "transition"},
        {"id": rows[1]["id"], "name": "Jump up", "count": "0"},
    ]


def test_refresh_from_another_thread_goes_through_the_graphical_thread(harness: Harness) -> None:
    _group(harness, "Late")

    harness.pane.refresh()

    assert harness.gui_calls
    assert [row["name"] for row in harness.pane.rows.rows()] == ["Saved transitions"]
    harness.run_gui_calls()
    assert [row["name"] for row in harness.pane.rows.rows()] == ["Saved transitions", "Late"]


def test_activating_a_row_opens_its_group_page(harness: Harness) -> None:
    request = harness.pane._activate("saved")

    assert request is not None
    assert (request.kind, request.ref) == (TAB_KIND, "saved")


def test_the_contributions_declare_the_activity_section_tab_and_dialogs(harness: Harness) -> None:
    contributions = harness.pane.contributions()

    [activity] = [item for item in contributions if isinstance(item, PluginActivity)]
    assert (activity.activity_id, activity.title, activity.side) == (
        "transitions",
        "Transitions",
        "left",
    )
    assert activity.icon == "transition"
    assert [action.action_id for action in activity.actions] == ["new_group"]
    [section] = [item for item in contributions if isinstance(item, SidebarSection)]
    assert (section.section_id, section.activity) == ("groups", "transitions")
    assert section.drop_keys == ("rekordbox.transition",)
    assert section.on_drop is not None
    [tab] = [item for item in contributions if isinstance(item, TabKind)]
    assert tab.kind == "rekordbox.transitions"
    assert isinstance(tab.content, Path)
    assert tab.content.name == "group_page.qml"
    assert tab.backend is harness.backend
    actions = {item.action_id: item for item in contributions if isinstance(item, TabAction)}
    assert set(actions) == {"rename_group", "delete_group"}
    assert {item.tab_kind for item in actions.values()} == {"rekordbox.transitions"}
    dialogs = [item.dialog_id for item in contributions if isinstance(item, PluginDialog)]
    assert {"new_group", "rename_group", "delete_group"} <= set(dialogs)


def test_the_tab_actions_are_disabled_on_the_fixed_group_with_a_reason(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    actions = {
        item.action_id: item for item in harness.pane.contributions() if isinstance(item, TabAction)
    }

    for action in actions.values():
        assert action.enabled is not None
        assert action.disabled_reason is not None
        assert action.enabled(SAVED_GROUP_ID) is False
        assert action.disabled_reason(SAVED_GROUP_ID) == (
            "The default group cannot be renamed"
            if action.action_id == "rename_group"
            else "The default group cannot be deleted"
        )
        assert action.enabled(ukg) is True
        assert action.disabled_reason(ukg) == ""


def test_the_service_offers_the_pane_with_every_earlier_contribution(tmp_path: Path) -> None:
    database = Database(tmp_path / "mtee.sqlite3")
    database.migrate()
    database.migrate_plugin(PLUGIN_ID, discover_migrations(MIGRATIONS))
    context = PluginContext(
        plugin_id=PLUGIN_ID,
        database=database,
        library=cast(LibraryAccess, FakeLibrary()),
        playlists=MagicMock(),
        jobs=MagicMock(),
        files=MagicMock(),
        settings=MagicMock(),
        base_dir=tmp_path / "plugin-data" / PLUGIN_ID,
        notify=lambda text: None,
        log=logging.getLogger("tests.rekordbox.transitions_ui"),
    )

    kinds = [type(item).__name__ for item in create(context).contributions()]

    assert {"TrackChapters", "StartupTask", "PlaylistExportTarget", "SettingsPage"} <= set(kinds)
    assert kinds.count("ChapterAction") == 2
    assert kinds.count("Shortcut") == 1
    assert kinds.count("PluginDialog") == 4
    assert kinds.count("PluginActivity") == 1
    assert kinds.count("SidebarSection") == 1
    assert kinds.count("TabKind") == 1
    assert kinds.count("TabAction") == 2


# ------------------------------------------------------------------ QML


# The engines and components must outlive the items they create.
_KEPT: list[object] = []


def _load(name: str, initial: dict[str, object]) -> QObject:
    engine = QQmlEngine()
    engine.addImportPath(str(qml_dir()))
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(UI / name)))
    _KEPT.extend([engine, component])
    created = component.createWithInitialProperties(initial)
    assert created is not None, [error.toString() for error in component.errors()]
    _KEPT.append(created)
    return created


class FakePageBackend(QObject):
    """Two items for the page: one with a note, one without. Writes are recorded, not stored."""

    changed = Signal()

    def __init__(self, items: list[dict[str, Any]], groups: list[dict[str, Any]]) -> None:
        super().__init__()
        self._items = items
        self._groups = groups
        self.played: list[str] = []
        self.notes: list[tuple[str, str]] = []
        self.revealed: list[str] = []
        self.added: list[tuple[str, str]] = []
        self.removed: list[tuple[str, str]] = []
        self.deleted: list[str] = []
        self.moved: list[tuple[str, str, int]] = []

    @Slot(str)
    def revealTrack(self, transition_id: str) -> None:  # noqa: N802 (a QML slot name)
        self.revealed.append(transition_id)

    @Slot(str, str)
    def addToGroup(self, transition_id: str, group_id: str) -> None:  # noqa: N802
        self.added.append((transition_id, group_id))

    @Slot(str, str)
    def removeFromGroup(self, transition_id: str, group_id: str) -> None:  # noqa: N802
        self.removed.append((transition_id, group_id))

    @Slot(str, str, int)
    def move(self, transition_id: str, group_id: str, delta: int) -> None:
        self.moved.append((transition_id, group_id, delta))

    @Slot(str)
    def delete(self, transition_id: str) -> None:
        self.deleted.append(transition_id)

    @Property(list, notify=changed)
    def groups(self) -> list[dict[str, Any]]:
        return self._groups

    @Slot(str, result=list)
    def items(self, group_id: str) -> list[dict[str, Any]]:
        """The same items for every group: the tests choose the group with the tab."""
        return self._items

    @Slot(str)
    def jump(self, transition_id: str) -> None:
        self.played.append(transition_id)

    @Slot(str, str)
    def setNote(self, transition_id: str, note: str) -> None:  # noqa: N802 (a QML slot name)
        self.notes.append((transition_id, note))


def _page_items() -> list[dict[str, Any]]:
    base = {"subtitleTime": "9:04", "trackId": "rec", "groups": [SAVED_GROUP_ID]}
    return [
        {
            **base,
            "id": "t1",
            "title": "Intro → Pushing",
            "recording": "01 FUN IMPRO",
            "note": "nice drop",
        },
        {**base, "id": "t2", "title": "… → Last", "recording": "01 FUN IMPRO", "note": ""},
    ]


def _page(
    items: list[dict[str, Any]], ref: str = SAVED_GROUP_ID
) -> tuple[QObject, FakePageBackend]:
    backend = FakePageBackend(
        items,
        [{"id": SAVED_GROUP_ID, "name": "Saved transitions", "fixed": True, "count": len(items)}],
    )
    tab = {"id": "tab1", "ref": ref, "kind": TAB_KIND}
    created = _load("group_page.qml", {"backend": backend, "tab": tab})
    return created, backend


def _named(root: QObject, object_name: str) -> list[QQuickItem]:
    """Every visual item with this name. ``findChild`` does not reach the delegates of a Repeater,
    so the visual tree is walked instead."""
    found: list[QQuickItem] = []
    pending: list[QObject] = [root]
    while pending:
        current = pending.pop()
        if isinstance(current, QQuickItem):
            if current.objectName() == object_name:
                found.append(current)
            pending.extend(current.childItems())
    return found


def _visible(root: QObject, object_name: str) -> list[QQuickItem]:
    return [item for item in _named(root, object_name) if item.isVisible()]


def _texts_below(item: QQuickItem) -> list[str]:
    texts: list[str] = []
    pending: list[QObject] = [item]
    while pending:
        current = pending.pop()
        if isinstance(current, QQuickItem):
            pending.extend(current.childItems())
        text = current.property("text")
        if isinstance(text, str):
            texts.append(text)
    return texts


def test_group_page_shows_a_note_box_only_for_the_item_with_a_note(qapp: object) -> None:
    created, _ = _page(_page_items())

    boxes = _visible(created, "transitionNote")
    assert len(boxes) == 1
    assert "nice drop" in _texts_below(boxes[0])
    titles = sorted(item.property("text") for item in _visible(created, "transitionTitle"))
    assert titles == sorted(["… → Last", "Intro → Pushing"])


def test_group_page_shows_the_count_and_the_time_of_each_item(qapp: object) -> None:
    created, _ = _page(_page_items())

    count = created.findChild(QObject, "transitionsCount")
    assert count is not None
    assert count.property("text") == "2 transitions"
    times = {item.property("text") for item in _visible(created, "transitionTime")}
    assert times == {"9:04"}


def test_group_page_of_an_empty_group_says_how_to_start(qapp: object) -> None:
    created, _ = _page([])

    empty = created.findChild(QObject, "transitionsEmpty")
    assert empty is not None
    assert empty.property("visible") is True
    assert empty.property("text") == "No transitions yet. Press Ctrl+T while a recording plays."


def test_group_page_title_is_the_group_name(qapp: object) -> None:
    created, _ = _page(_page_items())

    title = created.findChild(QObject, "transitionsGroupTitle")
    assert title is not None
    assert title.property("text") == "Saved transitions"


def test_group_page_loads_with_the_real_backend(harness: Harness) -> None:
    _save(harness, 544.0, "Intro", "Pushing", note="nice drop")
    ukg = _group(harness, "UKG")
    created = _load(
        "group_page.qml",
        {"backend": harness.backend, "tab": {"id": "tab2", "ref": ukg, "kind": TAB_KIND}},
    )

    assert created.findChild(QObject, "transitionsEmpty") is not None
    title = created.findChild(QObject, "transitionsGroupTitle")
    assert title is not None
    assert title.property("text") == "UKG"


def test_new_group_dialog_shows_the_refusal_under_the_field(harness: Harness) -> None:
    created = _load("new_group.qml", {"backend": harness.backend, "dialog": None})
    field = created.findChild(QObject, "transitionsGroupName")
    assert field is not None
    field.setProperty("text", "Saved transitions")

    assert _call_qml(created, "create")

    problem = created.findChild(QObject, "transitionsGroupProblem")
    assert problem is not None
    assert problem.property("visible") is True
    assert problem.property("text").startswith("A group named")


def test_rename_dialog_starts_with_the_group_name(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    created = _load("rename_group.qml", {"backend": harness.backend, "ref": ukg, "dialog": None})

    field = created.findChild(QObject, "transitionsGroupName")
    assert field is not None
    assert field.property("text") == "UKG"


def test_delete_dialog_names_the_group_and_says_the_transitions_stay(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    created = _load("delete_group.qml", {"backend": harness.backend, "ref": ukg, "dialog": None})

    text = created.findChild(QObject, "transitionsDeleteText")
    assert text is not None
    assert text.property("text") == (
        'Delete "UKG"? Its transitions stay in Saved transitions and in their other groups.'
    )


def test_play_from_here_in_the_menu_jumps_through_the_backend(qapp: object) -> None:
    created, backend = _page(_page_items())

    assert _call_qml(created, "chosen", "play", {"id": "t2"})

    assert backend.played == ["t2"]


def test_a_note_edited_in_place_is_saved_once_through_set_note(qapp: object) -> None:
    created, backend = _page(_page_items())

    assert _call_qml(created, "beginNote", "t2")
    assert _call_qml(created, "commitNote", "t2", "new drop")
    # Enter and then the field losing focus both commit: the second call changes nothing.
    assert _call_qml(created, "commitNote", "t2", "new drop")

    assert backend.notes == [("t2", "new drop")]


def _call_qml(item: QObject, method: str, *args: Any) -> bool:
    """Call a QML function of ``item`` by name; the arguments reach QML as QVariant values."""
    holders = [Q_ARG("QVariant", value) for value in args]
    # PySide6 takes the method name as text at run time; its stub asks for bytes.
    return bool(
        QMetaObject.invokeMethod(item, method, *holders)  # pyright: ignore[reportArgumentType, reportCallIssue]
    )


def _sized_page(
    items: list[dict[str, Any]], width: int, groups: list[dict[str, Any]] | None = None
) -> tuple[QObject, FakePageBackend]:
    """The page at a window width; ``groups`` defaults to Saved transitions alone."""
    backend = FakePageBackend(
        items,
        groups or [{"id": SAVED_GROUP_ID, "name": "Saved transitions", "fixed": True, "count": 2}],
    )
    created = _load(
        "group_page.qml",
        {"backend": backend, "tab": {"id": "tab1", "ref": SAVED_GROUP_ID, "kind": TAB_KIND}},
    )
    created.setProperty("width", width)
    created.setProperty("height", 600)
    return created, backend


def _scene_x(item: QObject) -> float:
    assert isinstance(item, QQuickItem)
    return item.mapToScene(QPointF(0, 0)).x()


# ------------------------------------------------------------------ the group page: layout


@pytest.mark.parametrize(("width", "pad"), [(1400, 24), (500, 12)])
def test_group_page_starts_left_like_the_playlist_page_and_fills_the_width(
    qapp: object, width: int, pad: int
) -> None:
    created, _ = _sized_page(_page_items(), width)

    title = created.findChild(QObject, "transitionsGroupTitle")
    [row, *_] = _visible(created, "transitionRow")
    assert title is not None
    assert _scene_x(title) == pad
    assert _scene_x(row) == pad
    assert isinstance(title, QQuickItem)
    assert title.width() == width - 2 * pad
    assert isinstance(row, QQuickItem)
    assert row.width() == width - 2 * pad


def test_group_page_is_not_centred_on_a_wide_window(qapp: object) -> None:
    created, _ = _sized_page(_page_items(), 2400)

    [row, *_] = _visible(created, "transitionRow")
    assert _scene_x(row) == 24
    assert isinstance(row, QQuickItem)
    assert row.width() == 2400 - 48


# ------------------------------------------------------------------ the group page: the menu


def _plain(value: Any) -> Any:
    """A QML value as Python data: a JS array or object comes back as a QJSValue."""
    return value.toVariant() if isinstance(value, QJSValue) else value


def _menu_entries(created: QObject) -> list[dict[str, Any]]:
    menu = created.findChild(QObject, "transitionMenu")
    assert menu is not None
    return [entry for group in _plain(menu.property("groups")) for entry in group["items"]]


def _menu_labels(created: QObject) -> list[str]:
    return [entry["label"] for entry in _menu_entries(created)]


def _open_menu(created: QObject, item: dict[str, Any]) -> None:
    """Build the menu of a row without showing it (no window in the tests)."""
    assert _call_qml(created, "buildMenu", item)


def test_the_menu_of_a_saved_transition_offers_play_groups_note_mix_delete_then_moves(
    qapp: object,
) -> None:
    ukg = {"id": "ukg", "name": "UKG", "fixed": False, "count": 0}
    created, _ = _sized_page(
        _page_items(),
        1000,
        [
            {"id": SAVED_GROUP_ID, "name": "Saved transitions", "fixed": True, "count": 2},
            ukg,
        ],
    )

    _open_menu(created, {"id": "t1", "note": "nice drop", "groups": [SAVED_GROUP_ID]})

    assert _menu_labels(created) == [
        "Play",
        "Add to group",
        "Edit note",
        "Go to mix",
        "Delete",
        "Move up",
        "Move down",
    ]


def test_the_menu_of_a_user_group_removes_from_it_and_lists_its_groups_with_checks(
    qapp: object,
) -> None:
    ukg = {"id": "ukg", "name": "UKG", "fixed": False, "count": 1}
    items = [{**_page_items()[0], "groups": [SAVED_GROUP_ID, "ukg"]}]
    created, _ = _sized_page(
        items,
        1000,
        [
            {"id": SAVED_GROUP_ID, "name": "Saved transitions", "fixed": True, "count": 1},
            ukg,
        ],
    )
    created.setProperty("tab", {"id": "tab2", "ref": "ukg", "kind": TAB_KIND})

    _open_menu(created, {"id": "t1", "note": "", "groups": [SAVED_GROUP_ID, "ukg"]})

    assert "Remove from this group" in _menu_labels(created)
    assert "Delete" not in _menu_labels(created)
    [add] = [entry for entry in _menu_entries(created) if entry["id"] == "add"]
    assert [(entry["label"], entry["icon"]) for entry in _plain(add["submenu"])] == [
        ("UKG", "check")
    ]


def test_the_menu_items_act_through_the_backend(qapp: object) -> None:
    created, backend = _sized_page(_page_items(), 1000)

    assert _call_qml(created, "chosen", "mix", {"id": "t1"})
    assert _call_qml(created, "chosen", "play", {"id": "t2"})
    assert _call_qml(created, "chosen", "down", {"id": "t1"})
    assert _call_qml(created, "chosen", "delete", {"id": "t2"})
    assert _call_qml(created, "chosen", "group:ukg", {"id": "t1", "groups": []})
    assert _call_qml(created, "chosen", "group:ukg", {"id": "t1", "groups": ["ukg"]})

    assert backend.revealed == ["t1"]
    assert backend.played == ["t2"]
    assert backend.moved == [("t1", SAVED_GROUP_ID, 1)]
    assert backend.added == [("t1", "ukg")]
    assert backend.removed == [("t1", "ukg")]


def test_remove_in_a_user_group_unlinks_the_transition_from_that_group(qapp: object) -> None:
    ukg = {"id": "ukg", "name": "UKG", "fixed": False, "count": 1}
    created, backend = _sized_page(
        _page_items(),
        1000,
        [{"id": SAVED_GROUP_ID, "name": "Saved transitions", "fixed": True, "count": 2}, ukg],
    )
    created.setProperty("tab", {"id": "tab2", "ref": "ukg", "kind": TAB_KIND})

    assert _call_qml(created, "chosen", "remove", {"id": "t1"})

    assert backend.removed == [("t1", "ukg")]
    assert backend.deleted == []


# ------------------------------------------------------------------ the group page: drag


def test_a_transition_row_is_a_drag_source_for_the_transition_key(qapp: object) -> None:
    created, _ = _sized_page(_page_items(), 1000)

    source = created.findChild(QObject, "transitionDragSource")
    assert source is not None
    assert _plain(source.property("dragKeys")) == ["rekordbox.transition"]
    assert source.property("dragging") is False
    assert len(_named(created, "transitionRowMouse")) == 2


def test_a_drag_carries_the_transition_id_and_its_title_until_it_ends(qapp: object) -> None:
    created, _ = _sized_page(_page_items(), 1000)
    source = created.findChild(QObject, "transitionDragSource")
    assert source is not None

    assert _call_qml(created, "beginDrag", "t2", "… → Last")
    assert source.property("dragPayload") == "t2"
    assert source.property("dragTitle") == "… → Last"
    assert source.property("dragging") is True

    assert _call_qml(created, "endDrag", False)
    assert source.property("dragging") is False


# ------------------------------------------------------------------ the pane: drop and Go to mix


def test_dropping_a_transition_on_a_group_adds_it_and_says_so(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0, "Intro", "Pushing")

    harness.pane._drop(ukg, transition)

    assert [item["id"] for item in harness.backend.items(ukg)] == [transition]
    assert harness.notices == ["Added to UKG"]
    assert harness.refreshes == 1
    assert [row["count"] for row in harness.pane.rows.rows()] == ["1", "1"]


def test_dropping_on_saved_transitions_does_nothing(harness: Harness) -> None:
    transition = _save(harness, 10.0)

    harness.pane._drop(SAVED_GROUP_ID, transition)

    assert harness.notices == []
    assert harness.refreshes == 0
    assert [item["id"] for item in harness.backend.items(SAVED_GROUP_ID)] == [transition]


def test_dropping_on_a_group_that_already_holds_it_does_nothing(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0)
    harness.store.add_to_group(transition, ukg)

    harness.pane._drop(ukg, transition)

    assert harness.notices == []
    assert harness.refreshes == 0
    assert [item["id"] for item in harness.backend.items(ukg)] == [transition]


def test_a_drop_of_a_missing_transition_or_on_a_missing_group_does_nothing(
    harness: Harness,
) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0)

    harness.pane._drop(ukg, "no-such-transition")
    harness.pane._drop("no-such-group", transition)

    assert harness.notices == []
    assert harness.refreshes == 0
    assert harness.backend.items(ukg) == []


def test_the_groups_section_hands_a_drop_to_the_pane(harness: Harness) -> None:
    ukg = _group(harness, "UKG")
    transition = _save(harness, 10.0)
    [section] = [item for item in harness.pane.contributions() if isinstance(item, SidebarSection)]
    on_drop = section.on_drop
    assert on_drop is not None

    on_drop(ukg, transition)

    assert [item["id"] for item in harness.backend.items(ukg)] == [transition]


def test_go_to_mix_shows_the_recording_of_the_transition(harness: Harness) -> None:
    transition = _save(harness, 10.0)

    harness.backend.revealTrack(transition)

    assert harness.revealed == ["rec"]
    assert harness.notices == []


def test_go_to_mix_of_a_recording_no_longer_in_the_library_says_so(harness: Harness) -> None:
    transition = _save(harness, 10.0, track_id="gone")

    harness.backend.revealTrack(transition)

    assert harness.revealed == []
    assert harness.notices == ["This recording is no longer in the library."]


def test_go_to_mix_of_a_missing_transition_says_so(harness: Harness) -> None:
    harness.backend.revealTrack("no-such-transition")

    assert harness.notices == ["This transition no longer exists."]


def test_group_page_reads_its_group_when_the_tab_is_set_after_the_load(qapp: object) -> None:
    """The core loads the page with the backend, then binds ``tab``: the items must follow."""
    backend = FakePageBackend(
        _page_items(),
        [{"id": SAVED_GROUP_ID, "name": "Saved transitions", "fixed": True, "count": 2}],
    )
    created = _load("group_page.qml", {"backend": backend})
    assert not _visible(created, "transitionTitle")

    created.setProperty("tab", {"id": "tab1", "ref": SAVED_GROUP_ID, "kind": TAB_KIND})

    assert len(_visible(created, "transitionTitle")) == 2
    title = created.findChild(QObject, "transitionsGroupTitle")
    assert title is not None
    assert title.property("text") == "Saved transitions"
