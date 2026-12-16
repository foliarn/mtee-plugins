"""The Rekordbox plugin: tracklists of Rekordbox recordings and playlist export to rekordbox.xml."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path

from mtee.plugins.api import (
    Chapter,
    Contribution,
    JobContext,
    LibraryScanned,
    PluginContext,
    PluginService,
    SettingsPage,
    StartupTask,
    TrackChapters,
)

from . import index
from .export import export_target
from .export_ui import SettingsBackend
from .transition_actions import TransitionActions
from .transitions_ui import TransitionsPane

HERE = Path(__file__).resolve().parent
SETTINGS_QML = HERE / "ui" / "settings.qml"


class Service:
    """Indexes the cue sheets of the library, answers the tracklist contribution and exports."""

    def __init__(self, context: PluginContext) -> None:
        self._context = context
        self._closed = False
        # The backend of the Settings page: the jump preroll.
        self._settings_backend = SettingsBackend(context)
        # Plan 148: the Transitions pane and its group page (P4, P5); a save refreshes the pane.
        self._transitions_pane = TransitionsPane(context, jump=self._jump_transition)
        # Plan 148: Ctrl+T, the entry menu (save, remove), and the jump of the Transitions pane.
        self._transitions = TransitionActions(context, on_change=self._transitions_pane.refresh)

    def contributions(self) -> Sequence[Contribution]:
        return [
            TrackChapters("recordings", self._has_chapters, self._chapters),
            LibraryScanned(self._library_scanned),
            StartupTask("index", self._startup),
            export_target(self._context),
            SettingsPage("settings", "Settings", SETTINGS_QML, backend=self._settings_backend),
            *self._transitions.contributions(),
            *self._transitions_pane.contributions(),
        ]

    def _jump_transition(self, transition_id: str) -> None:
        self._transitions.jump(transition_id)

    def unload(self) -> None:
        self._closed = True

    def _has_chapters(self, track_ids: Sequence[str]) -> Collection[str]:
        return index.has_chapters(self._context, track_ids)

    def _chapters(self, track_id: str) -> Sequence[Chapter]:
        return index.chapters(self._context, track_id)

    def _library_scanned(self, root: Path) -> None:
        """Graphical thread: index the scanned folder in a hidden job, then redraw the rows."""
        if self._closed:
            return
        context = self._context

        def run(job: JobContext) -> None:
            index.index_root(context, root, job)
            context.refresh_ui()

        context.jobs.submit(run, label="Rekordbox index", visible=False)

    def _startup(self, job: JobContext) -> None:
        """Index every library folder once the plugin runs, for example at first install."""
        if self._closed:
            return
        index.index_all(self._context, job)
        self._context.refresh_ui()


def create(context: PluginContext) -> PluginService:
    """Build the service; the core calls this only when the plugin is enabled."""
    return Service(context)
