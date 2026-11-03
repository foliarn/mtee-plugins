# MTEE plugins

The official plugin list of [MTEE](https://github.com/foliarn/MTEE). MTEE reads `index.json` at
the root of this repository and offers the plugins it lists in Settings > Plugins > Marketplace.

## Layout

- `index.json`: the plugin list (schema 1). One entry per plugin, each with its packages.
- `plugins/<id>/`: the source of each plugin, as it is packed.
- Packed `.mteeplugin` files are not kept in git. Each one is attached to a GitHub release, with
  one tag per plugin version named `<id>-<version>` (for example `hello-0.1.0`). The `url` of a
  package in `index.json` points to that release asset.

## index.json

    {
      "schema": 1,
      "plugins": [
        {
          "id": "hello", "title": "Hello", "description": "...", "author": "...",
          "homepage": "https://...", "licence": "GPL-3.0-or-later", "uses_network": false,
          "versions": [
            {
              "version": "0.1.0", "api_version": 1, "python": "3.12", "platform": "any",
              "url": "https://github.com/<owner>/<repo>/releases/download/<id>-<version>/<id>-<version>.mteeplugin",
              "sha256": "<64 lowercase hex digits>", "size": 26889,
              "released": "2026-11-03"
            }
          ]
        }
      ]
    }

The `sha256` and `size` must match the package file exactly.

## Submit a plugin

Open a pull request that adds your plugin folder under `plugins/` and the matching entry in
`index.json`. Attach the packed `<id>-<version>.mteeplugin` to a release tagged `<id>-<version>`
on this repository, then use that release address as the `url`. The plugin contract is in the
MTEE repository, in `docs/plugins.md`.
