"""The manifest of the Rekordbox plugin; the core reads it before it imports anything else."""

from mtee.plugins.api import PluginManifest

MANIFEST = PluginManifest(
    plugin_id="rekordbox",
    title="Rekordbox",
    description="Shows the tracklist of Rekordbox recordings and exports playlists to Rekordbox.",
    version="0.1.0",
    api_version=1,
    factory="mtee.plugins.rekordbox:create",
    uses_network=False,
)
