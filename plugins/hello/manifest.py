"""The manifest of the Hello test plugin; the core reads it before it imports anything else."""

from mtee.plugins.api import PluginManifest

MANIFEST = PluginManifest(
    plugin_id="hello",
    title="Hello",
    description="A test plugin that adds a status bar item saying Hello.",
    version="0.1.0",
    api_version=1,
    factory="mtee.plugins.hello:create",
    uses_network=False,
)
