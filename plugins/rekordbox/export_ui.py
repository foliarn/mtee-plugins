"""The Qt backend of the Settings page of the plugin: the jump preroll of the saved transitions.

The export file is chosen in the save dialog of each export (plan 149), so the page keeps no path.
"""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

from mtee.plugins.api import PluginContext

from .transition_actions import preroll_seconds, store_preroll


class SettingsBackend(QObject):
    """The jump preroll (plan 148, P3), read and set by the Settings page."""

    changed = Signal()

    def __init__(self, context: PluginContext) -> None:
        super().__init__()
        self._context = context

    @Property(int, notify=changed)
    def prerollSeconds(self) -> int:  # noqa: N802 (a QML property name)
        """How many seconds before a saved transition a jump starts (0 to 120)."""
        return preroll_seconds(self._context)

    @Slot(int)
    def setPrerollSeconds(self, value: int) -> None:  # noqa: N802 (a QML slot name)
        """Keep the jump preroll; the value is clamped to 0 to 120 seconds."""
        store_preroll(self._context, value)
        self.changed.emit()
