# ArtCraft Font Sources

Automated, per-foundry ArtCraft font indexes. These indexes follow the published `craft-font-index` schema 1.2 and contain metadata only; font binaries remain at the font's upstream repository.

## Add to ArtCraft Launcher

Add one or more of these URLs as custom font indexes:

- `https://deadpixeldesign.github.io/artcraft-font-sources/indexes/sil-fonts.json`
- `https://deadpixeldesign.github.io/artcraft-font-sources/indexes/league-of-moveable-type.json`
- `https://deadpixeldesign.github.io/artcraft-font-sources/indexes/velvetyne.json`
- `https://deadpixeldesign.github.io/artcraft-font-sources/indexes/fontshare.json`
- `https://deadpixeldesign.github.io/artcraft-font-sources/indexes/google-fonts.json`
- `https://deadpixeldesign.github.io/artcraft-font-sources/sources.json` (catalog containing all published indexes)

The generator collects SIL and Velvetyne fonts from upstream Git repositories. The League index checks its GitHub foundry repositories and the foundry's compiled families in Google's public font repository. Fontshare's catalog adapter includes only items explicitly marked `sil_ofl`, then requires a verifiable upstream GitHub repository with redistributable font files. Fontshare's ITF Free Font License (FFL) fonts are excluded because their license does not permit redistribution. Google Fonts is included as an additional source. Other open fonts under OFL 1.1, Apache 2.0, and Ubuntu Font Licence 1.0 may be indexed.

## License checks

Every listed font file and license is hashed from the bytes fetched from its upstream pinned revision. The generator rejects non-HTTPS file endpoints, files without a matching license, and licenses outside the redistribution allowlist. The OFL license file is published beside each installed font by ArtCraft; reserved names remain recorded for clients that modify font files.

## Local commands

```sh
python -m pip install -r requirements.txt
python generator.py
python validate.py --check-urls
```

`python generator.py --source sil-fonts` regenerates one source. `--offline-fixture` is intended only for schema smoke checks.

## Automation

GitHub Actions runs weekly and on demand, builds the indexes, validates their structure and all indexed URLs, then deploys the site and JSON indexes to GitHub Pages. A failed check blocks deployment.

GitHub Pages must be enabled with **Build and deployment → Source: GitHub Actions** once in repository settings. The first automated publish checks the Pages catalog and every indexed font/license URL before it reports success.

## Attribution

The fonts remain the property of their authors and are distributed under the license recorded for each family. This repository does not mirror font binaries. See the source-specific index and upstream license URLs before redistribution or modification.
