"""The Hello test plugin: one status bar item that says Hello, built on the plugin interface alone."""

from __future__ import annotations

from collections.abc import Sequence

from mtee.plugins.api import Contribution, PluginContext, PluginService, StatusItem


class Service:
    """Shows the status bar item; holds nothing that needs releasing."""

    def __init__(self, context: PluginContext) -> None:
        self._context = context

    def contributions(self) -> Sequence[Contribution]:
        self._context.status_item.update("Hello")
        return [StatusItem("hello", "cloud")]

    def unload(self) -> None:
        pass


def create(context: PluginContext) -> PluginService:
    """Build the service; the core calls this only when the plugin is enabled."""
    return Service(context)
