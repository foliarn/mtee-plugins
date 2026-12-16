"""The QML files of the plugin that the plain tests do not load, in the core's QML engine.

The Settings page shows the jump preroll read back from its backend, and an unbound page fails the
test. The export has no dialog of its own any more (plan 149): the save dialog belongs to the core.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from PySide6.QtCore import QObject, QUrl
from PySide6.QtQml import QQmlComponent, QQmlEngine

from mtee.assets import qml_dir  # pyright: ignore[reportMissingImports]
from mtee.plugins.rekordbox.export_ui import (  # pyright: ignore[reportMissingImports]
    SettingsBackend,
)

UI = Path(__file__).resolve().parents[2] / "plugins" / "rekordbox" / "ui"


class _Settings:
    def __init__(self, value: str | None) -> None:
        self.value = value

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.value if self.value is not None else default

    def set(self, key: str, value: str) -> None:
        self.value = value

    def delete(self, key: str) -> None:
        self.value = None


def _backend(preroll: str | None) -> SettingsBackend:
    context = SimpleNamespace(
        settings=_Settings(preroll),
        notify=lambda text: logging.getLogger("tests.rekordbox.qml").info(text),
    )
    return SettingsBackend(cast(Any, context))


# The engines and components must outlive the item they create: the item is kept by its engine.
_ENGINES: list[QQmlEngine] = []


def _create(name: str, backend: SettingsBackend | None) -> tuple[QQmlComponent, QObject]:
    engine = QQmlEngine()
    engine.addImportPath(str(qml_dir()))
    _ENGINES.append(engine)
    component = QQmlComponent(engine, QUrl.fromLocalFile(str(UI / name)))
    initial = {"backend": backend} if backend is not None else {}
    created = component.createWithInitialProperties(initial)
    assert created is not None, [error.toString() for error in component.errors()]
    return component, created


def test_settings_page_loads_without_a_backend(qapp: object) -> None:
    _, created = _create("settings.qml", None)

    assert created.objectName() == "rekordboxSettingsPage"


def test_settings_page_shows_the_stored_preroll(qapp: object) -> None:
    _, created = _create("settings.qml", _backend("25"))

    row = created.findChild(QObject, "rekordboxPreroll")
    assert row is not None
    assert row.property("value") == 25


def test_settings_page_defaults_the_preroll_to_ten_seconds(qapp: object) -> None:
    _, created = _create("settings.qml", _backend(None))

    row = created.findChild(QObject, "rekordboxPreroll")
    assert row is not None
    assert row.property("value") == 10
