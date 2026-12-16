"""Shared test configuration: the plugins are importable as ``mtee.plugins.<id>``.

The core imports a plugin folder as a subpackage of ``mtee.plugins``; the tests do the same,
so the modules of ``plugins/rekordbox`` are imported under the name they have at runtime.
"""

from __future__ import annotations

from pathlib import Path

import mtee.plugins

PLUGIN_DIR = Path(__file__).resolve().parents[1] / "plugins"

if str(PLUGIN_DIR) not in mtee.plugins.__path__:
    mtee.plugins.__path__.append(str(PLUGIN_DIR))
