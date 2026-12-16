"""The Transitions pane and the group page (plan 148, P4 and P5): the groups as the core draws them.

The pane is an activity of its own with one section listing the groups; a group opens a tab of the
plugin's kind, whose QML reads the backend; three dialogs name a group, rename it, or confirm its
deletion. The rows and the backend are read on the graphical thread. A change from a job thread
(a saved transition) goes through ``TransitionsPane.refresh``, which runs on that thread.

Recording titles come from the library in one batch per page; nothing else leaves the plugin's own
tables.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot

from mtee.plugins.api import (  # pyright: ignore[reportMissingImports]
    Contribution,
    PaneAction,
    PluginActivity,
    PluginContext,
    PluginDialog,
    PluginRowsModel,
    SidebarSection,
    TabAction,
    TabKind,
    TabRequest,
)

from .transition_actions import MISSING_TRANSITION, format_time
from .transitions import SAVED_GROUP_ID, Group, Transition, TransitionStore

HERE = Path(__file__).resolve().parent / "ui"
ACTIVITY_ID = "transitions"
ACTIVITY_TITLE = "Transitions"
ACTIVITY_ICON = "transition"
# A transition row is dragged onto a group row with this key (plan 149).
DRAG_KEY = "rekordbox.transition"
MISSING_RECORDING = "This recording is no longer in the library."
ADDED_TO_GROUP = "Added to {name}"
NEW_ACTION_ID = "new_group"
NEW_ACTION_TIP = "New group"
NEW_ACTION_ICON = "plus"
SECTION_ID = "groups"
SECTION_TITLE = "Groups"
TAB_KIND = "rekordbox.transitions"
TAB_QML = HERE / "group_page.qml"
RENAME_ACTION_ID = "rename_group"
DELETE_ACTION_ID = "delete_group"
NEW_DIALOG_ID = "new_group"
RENAME_DIALOG_ID = "rename_group"
DELETE_DIALOG_ID = "delete_group"
NEW_QML = HERE / "new_group.qml"
RENAME_QML = HERE / "rename_group.qml"
DELETE_QML = HERE / "delete_group.qml"
DIALOG_WIDTH = 440
DEFAULT_TITLE = "Transitions"
FIXED_RENAME_REASON = "The default group cannot be renamed"
FIXED_DELETE_REASON = "The default group cannot be deleted"
MISSING_GROUP_REASON = "This group no longer exists"
UNKNOWN_RECORDING = "Not in the library"
UNTITLED_RECORDING = "Untitled recording"


class TransitionsPane:
    """The rows of the groups, the contributions that show them, and the backend of the QML."""

    def __init__(self, context: PluginContext, jump: Callable[[str], None]) -> None:
        self.context = context
        self._jump = jump
        # Filled by ``contributions()``: the database may not be ready when the object is made.
        self.rows = PluginRowsModel()
        self.backend = TransitionsBackend(self)

    def contributions(self) -> list[Contribution]:
        # Called once while the plugin loads: fill the rows, but do not refresh the interface yet.
        self.rows.replace(self._group_rows())
        return [
            PluginActivity(
                ACTIVITY_ID,
                ACTIVITY_TITLE,
                ACTIVITY_ICON,
                actions=(
                    PaneAction(
                        NEW_ACTION_ID,
                        NEW_ACTION_TIP,
                        NEW_ACTION_ICON,
                        self._new_group,
                    ),
                ),
                side="left",
            ),
            SidebarSection(
                SECTION_ID,
                SECTION_TITLE,
                ACTIVITY_ID,
                self.rows,
                activate=self._activate,
                drop_keys=(DRAG_KEY,),
                on_drop=self._drop,
            ),
            TabKind(TAB_KIND, self._title, TAB_QML, backend=self.backend, icon=ACTIVITY_ICON),
            TabAction(
                RENAME_ACTION_ID,
                TAB_KIND,
                "Rename",
                self._rename,
                enabled=self._is_renamable,
                disabled_reason=self._rename_reason,
            ),
            TabAction(
                DELETE_ACTION_ID,
                TAB_KIND,
                "Delete",
                self._delete,
                kind="ghost",
                enabled=self._is_renamable,
                disabled_reason=self._delete_reason,
            ),
            PluginDialog(NEW_DIALOG_ID, NEW_QML, backend=self.backend, width=DIALOG_WIDTH),
            PluginDialog(RENAME_DIALOG_ID, RENAME_QML, backend=self.backend, width=DIALOG_WIDTH),
            PluginDialog(DELETE_DIALOG_ID, DELETE_QML, backend=self.backend, width=DIALOG_WIDTH),
        ]

    # --- state

    def store(self) -> TransitionStore:
        return TransitionStore(self.context)

    def group(self, group_id: str) -> Group | None:
        return next((item for item in self.store().groups() if item.id == group_id), None)

    def jump(self, transition_id: str) -> None:
        self._jump(transition_id)

    def refresh(self) -> None:
        """Any thread: show the groups again and let the open pages read again."""
        self.context.run_on_gui(self.apply)

    def apply(self) -> None:
        """Graphical thread: rebuild the group rows, tell the pages, and redraw the tabs."""
        self.rows.replace(self._group_rows())
        self.backend.changed.emit()
        self.context.refresh_ui()

    def _group_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for group in self.store().groups():
            row: dict[str, Any] = {"id": group.id, "name": group.name, "count": str(group.count)}
            if group.fixed:
                row["icon"] = ACTIVITY_ICON
            rows.append(row)
        return rows

    # --- pane, section and tab

    def _new_group(self) -> None:
        self.context.open_dialog(NEW_DIALOG_ID, "")

    def _activate(self, row_id: str) -> TabRequest | None:
        return TabRequest(TAB_KIND, row_id)

    def _drop(self, row_id: str, payload: str) -> None:
        """Graphical thread: a transition dropped on a group row joins that group.

        Dropping on Saved transitions, or on a group that already holds the transition, changes
        nothing and says nothing. A group or a transition that is gone changes nothing either.
        """
        store = self.store()
        group = self.group(row_id)
        transition = store.get(payload)
        if group is None or group.id == SAVED_GROUP_ID or transition is None:
            return
        if any(item.id == payload for item in store.list_group(row_id)):
            return
        try:
            store.add_to_group(payload, row_id)
        except (LookupError, ValueError) as error:
            self.context.notify(str(error))
            return
        self.context.notify(ADDED_TO_GROUP.format(name=group.name))
        self.apply()

    def _title(self, ref: str) -> str:
        group = self.group(ref)
        return group.name if group is not None else DEFAULT_TITLE

    def _is_renamable(self, ref: str) -> bool:
        group = self.group(ref)
        return group is not None and not group.fixed

    def _rename_reason(self, ref: str) -> str:
        group = self.group(ref)
        if group is None:
            return MISSING_GROUP_REASON
        return FIXED_RENAME_REASON if group.fixed else ""

    def _delete_reason(self, ref: str) -> str:
        group = self.group(ref)
        if group is None:
            return MISSING_GROUP_REASON
        return FIXED_DELETE_REASON if group.fixed else ""

    def _rename(self, ref: str) -> None:
        self.context.open_dialog(RENAME_DIALOG_ID, ref)

    def _delete(self, ref: str) -> None:
        self.context.open_dialog(DELETE_DIALOG_ID, ref)


class TransitionsBackend(QObject):
    """The Qt side of the group page and of the three group dialogs.

    Reads are cheap store calls. A write that the store refuses returns or notifies the sentence
    of the refusal, and changes nothing. Every write that works refreshes the pane.
    """

    changed = Signal()

    def __init__(self, pane: TransitionsPane) -> None:
        super().__init__()
        self._pane = pane

    @Property(list, notify=changed)
    def groups(self) -> list[dict[str, Any]]:
        """Every group: id, name, fixed and count, the fixed one first."""
        return [
            {"id": group.id, "name": group.name, "fixed": group.fixed, "count": group.count}
            for group in self._pane.store().groups()
        ]

    @Slot(str, result=list)
    def items(self, group_id: str) -> list[dict[str, Any]]:
        """The transitions of a group, in its order: id, title, subtitleTime, recording, trackId,
        note and groups (the identifiers of every group it is in). Empty for no such group."""
        store = self._pane.store()
        try:
            transitions = store.list_group(group_id)
            memberships = store.group_memberships(group_id)
        except LookupError:
            return []
        titles, covers = self._recordings({transition.track_id for transition in transitions})
        return [
            _item(transition, titles, memberships.get(transition.id, []), covers)
            for transition in transitions
        ]

    @Slot(str, result=str)
    def groupName(self, group_id: str) -> str:  # noqa: N802 (a QML slot name)
        group = self._pane.group(group_id)
        return "" if group is None else group.name

    @Slot(str)
    def jump(self, transition_id: str) -> None:
        self._pane.jump(transition_id)

    @Slot(str)
    def revealTrack(self, transition_id: str) -> None:  # noqa: N802 (a QML slot name)
        """Go to mix: show the recording of the transition in the library (plan 149)."""
        transition = self._pane.store().get(transition_id)
        if transition is None:
            self._pane.context.notify(MISSING_TRANSITION)
            return
        try:
            self._pane.context.navigation.reveal_track(transition.track_id)
        except LookupError:
            self._pane.context.notify(MISSING_RECORDING)

    @Slot(str, str)
    def setNote(self, transition_id: str, note: str) -> None:  # noqa: N802 (a QML slot name)
        self._notify_refusal(lambda store: store.set_note(transition_id, note))

    @Slot(str, str)
    def addToGroup(self, transition_id: str, group_id: str) -> None:  # noqa: N802
        self._notify_refusal(lambda store: store.add_to_group(transition_id, group_id))

    @Slot(str, str)
    def removeFromGroup(self, transition_id: str, group_id: str) -> None:  # noqa: N802
        self._notify_refusal(lambda store: store.remove_from_group(transition_id, group_id))

    @Slot(str, str, int)
    def move(self, transition_id: str, group_id: str, delta: int) -> None:
        self._notify_refusal(lambda store: store.move(transition_id, group_id, delta))

    @Slot(str)
    def delete(self, transition_id: str) -> None:
        """Delete a transition everywhere (the page asks first)."""
        self._notify_refusal(lambda store: store.delete(transition_id))

    @Slot(str, result=str)
    def createGroup(self, name: str) -> str:  # noqa: N802 (a QML slot name)
        """Create a group; the sentence of a refusal (empty or duplicate name), or ""."""
        return self._write(lambda store: store.create_group(name))

    @Slot(str, str, result=str)
    def renameGroup(self, group_id: str, name: str) -> str:  # noqa: N802 (a QML slot name)
        return self._write(lambda store: store.rename_group(group_id, name))

    @Slot(str, result=str)
    def deleteGroup(self, group_id: str) -> str:  # noqa: N802 (a QML slot name)
        return self._write(lambda store: store.delete_group(group_id))

    # --- helpers

    def _recordings(self, track_ids: set[str]) -> tuple[dict[str, str], dict[str, str]]:
        """The titles and the cover images of the recordings, by track id."""
        if not track_ids:
            return {}, {}
        found = self._pane.context.library.tracks(sorted(track_ids))
        titles = {track.track_id: track.title for track in found}
        covers = {track.track_id: getattr(track, "cover_url", "") for track in found}
        return titles, covers

    def _write(self, change: Callable[[TransitionStore], object]) -> str:
        """Run one change; the sentence of a refusal, or "" after the pane was refreshed."""
        try:
            change(self._pane.store())
        except (LookupError, ValueError) as error:
            return str(error)
        self._pane.apply()
        return ""

    def _notify_refusal(self, change: Callable[[TransitionStore], object]) -> None:
        message = self._write(change)
        if message:
            self._pane.context.notify(message)


def _item(
    transition: Transition,
    titles: Mapping[str, str],
    groups: list[str],
    covers: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """One row of the page. ``A → B`` with either side as an ellipsis; the recording title alone
    when both sides are empty."""
    recording = titles.get(transition.track_id, "") or UNKNOWN_RECORDING
    left, right = transition.from_title, transition.to_title
    if left or right:
        title = f"{left or '…'} → {right or '…'}"
    else:
        title = recording if recording != UNKNOWN_RECORDING else UNTITLED_RECORDING
    return {
        "id": transition.id,
        "title": title,
        "subtitleTime": format_time(transition.position_seconds),
        "recording": recording,
        "trackId": transition.track_id,
        "coverUrl": (covers or {}).get(transition.track_id, ""),
        "note": transition.note,
        "groups": list(groups),
    }
