# Rubigo catalog

**Fork of [pezzotto.ai launcher-catalog](https://github.com/pezzottoai/launcher-catalog), by Marco Montanari.**

The catalog of open-source applications installed by
[Rubigo](https://github.com/SimDamDev/rubigo). Some of them imitate a
closed-source original; for those, the grade comes from [pezzotto.ai](https://pezzotto.ai).
Each application is one JSON file in `apps/`; topics live in `topics.json`. CI validates every
file and publishes the merged `index.json` together with its minisign signature, which is what
the launcher downloads.

Why a fork: the pezzotto.ai catalog has not changed since 30 October 2026, and its pinned
versions fall behind upstream (PhotoCraft v0.17.0 against v0.23.1, for example). This fork
keeps them current.

Work happens on a private Forgejo instance. This GitHub repository is a push mirror of it.

## Inclusion rules

- The application is free/open source: an OSI- or FSF-approved license (SPDX id in `license`)
  and a public source repository (`source_code`).
- It installs from an official source: Flathub, winget-pkgs, Homebrew, or the project's own
  releases. No repackaged binaries.
- It runs on at least one of Linux, Windows, macOS.

## Manifest format (schema_version 1)

Full definition: [`schema/app.schema.json`](schema/app.schema.json) (JSON Schema 2020-12).

```json
{
  "$schema": "../schema/app.schema.json",
  "schema_version": 1,
  "id": "org.keepassxc.KeePassXC",
  "name": "KeePassXC",
  "summary": "Cross-platform password manager",
  "description": "Optional longer text. Blank lines separate paragraphs.",
  "developer": "KeePassXC team",
  "license": "GPL-3.0-or-later",
  "homepage": "https://keepassxc.org",
  "source_code": "https://github.com/keepassxreboot/keepassxc",
  "icon": "https://example.org/icon.png",
  "topics": ["security"],
  "tags": ["passwords", "kdbx"],
  "installers": [
    { "platform": "linux", "arch": ["x86_64"], "kind": "download", "format": "appimage",
      "github": { "repo": "keepassxreboot/keepassxc", "asset": "^KeePassXC-[0-9.]+-x86_64\\.AppImage$" } },
    { "platform": "linux",   "kind": "flatpak",  "ref": "org.keepassxc.KeePassXC" },
    { "platform": "windows", "kind": "winget",   "package": "KeePassXCTeam.KeePassXC" },
    { "platform": "macos",   "kind": "homebrew", "package": "keepassxc", "cask": true }
  ]
}
```

- `id`: reverse-DNS. Reuse the AppStream/Flathub id when there is one. The file is `apps/<id>.json`.
- `topics`: ids from `topics.json`; the first is the primary topic.
- `pezzotto`: present when the app is a knock-off listed on pezzotto.ai; written by `scripts/pezzotto_sync.py` (below).
- `installers`: in order of preference. The launcher uses the first entry matching the user's
  platform and architecture whose tool (flatpak, winget, brew) is present.

### Installer kinds

| kind | fields | notes |
|---|---|---|
| `flatpak` | `ref`, `remote` (default `flathub`) | Linux only, installed per-user |
| `winget` | `package` | Windows only |
| `homebrew` | `package`, `cask` (default `true`) | macOS (and Linux for formulae) |
| `download` | `format`, `url` + `sha256` (pinned file) and/or `github` {`repo`, `asset` regex} | handled by the launcher itself; `scripts/pin.py` fills `url`, `sha256`, `version` |

`download` formats: `appimage` and `binary` (single executable), `archive` (`.zip`/`.tar.gz`,
needs `exec` = path of the executable inside; `strip_root` drops a single top-level folder,
default `true`), `installer` (`.msi`/`.exe`/`.dmg`/`.pkg`/`.deb`, opened with the OS).

Any installer may set `run`: the argv used by the Launch button. `{dir}` expands to the install
directory of a `download` installer.

### Knock-offs and `pezzotto`

An app that imitates a closed-source original is graded by
[pezzotto.ai](https://pezzotto.ai) (in Italian slang, a *pezzotto* is a knock-off). `scripts/pezzotto_sync.py` copies
that verdict into the manifest, matching the site's `catalog/clones.json` to the apps here by
source repository:

```json
"pezzotto": {
  "entry": "rustgis",
  "of": "ArcGIS Pro (Esri)",
  "original": "https://www.esri.com/en-us/arcgis/products/arcgis-pro/overview",
  "grade": "B",
  "verified": "desk",
  "status": "alive",
  "checked": "2026-10-30",
  "coverage": ["ribbon (Home/Data/Style/Edit/Analyze/View/Publish)", "…"],
  "missing": ["geodatabase (.gdb) editing", "…"]
}
```

The launcher shows all of it, under an `IMITATION` badge: what the app imitates, the grade (A: fools you at arm's
length, B: from three metres, C: from across the street, D: you'd have to be told), whether
anyone at the stall actually ran it (`verified`: `run`) or graded it from docs and screenshots
(`desk`), and what the original has that the clone lacks. The block is never edited by hand:
to change a grade, change the stall's entry and rerun the script. CI reports drift on its
weekly run.

### Pinned releases and `certified`

A `download` installer with only `github` makes the launcher fetch whatever the latest release
is at install time: trust rests on the upstream GitHub account alone. `scripts/pin.py` resolves
each such installer to one exact release file and records `url`, `sha256` and `version` next to
the `github` block, which stays as the pointer to newer releases. Once every download of an app
is pinned, the script adds

```json
"certified": { "level": "pinned", "date": "2026-10-30" }
```

and CI refuses a certified app that loses a pin. The launcher shows the pin in the app details,
and in strict mode (`--strict` or `RUBIGO_STRICT=1`) it installs only pinned
downloads. The weekly CI run reports pins that fell behind upstream; refresh them with
`scripts/pin.py` (one app: `scripts/pin.py <id>`) and open a pull request.

## Release notes

`notes.json` holds the last 3 stable versions of each app: number, date, a plain-text excerpt and a
link. `scripts/notes.py` collects them from GitHub releases, or from Flathub for the apps that have
none there, and never goes past the version pinned here. `build_index.py` checks them and copies
them into `index.json`, so the launcher shows them without asking GitHub. Run it after `pin.py`.

## Known security flaws

`advisories.json` holds the published flaws of the versions on offer. Every day the forge runs
`scripts/advisories.py`, which reads the security advisories of each app's GitHub repository, and the
NVD for the apps named in the script. A flaw is kept only when its affected range is readable and
holds a version installed from here; the others are printed as "unclear", for a human to look at.
The launcher shows the flaws above the description. No flaw listed does not mean an app is safe: the
libraries inside the apps are not checked.

## Release of Rubigo

`rubigo.json` names the release that installed copies of Rubigo update to. After a release is
published and tried: `python scripts/release.py vX.Y.Z`, then a pull request.

## Signed index

The forge signs `index.json` with the catalog key and publishes `index.json.minisig` beside it. The
launcher embeds the public key and refuses an index whose signature is missing or does not
verify, so a mirror, a proxy or a hijacked DNS entry cannot feed it a different catalog. The
signature is standard [minisign](https://jedisct1.github.io/minisign/):

```sh
minisign -Vm index.json -p keys/rubigo-catalog.pub
# or, with no tools beyond Python:
python scripts/sign_index.py verify --pub keys/rubigo-catalog.pub index.json
```

Public key: [`keys/rubigo-catalog.pub`](keys/rubigo-catalog.pub). The private key is an Ed25519
key, stored only in the maintainer's password vault and in the `CATALOG_SIGNING_KEY` secret of
the forge; GitHub never has it, it only verifies. To rotate it: generate a new key, replace the
public key file and the secret, and ship a Rubigo release with the new `CATALOG_PUBLIC_KEY`.

## Adding an application

1. Copy an existing file in `apps/` to `apps/<id>.json` and edit it.
2. Pin its downloads, pull in the stall's verdict if it is a knock-off, then check it:
   ```sh
   pip install jsonschema
   python scripts/pin.py <id>
   python scripts/notes.py <id>
   python scripts/pezzotto_sync.py
   python scripts/build_index.py --check-remote --enrich
   ```
3. Open a pull request. Don't commit `index.json` or `index.json.minisig`; CI rebuilds and signs them.
