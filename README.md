# Rubigo catalog

**Fork of [pezzotto.ai launcher-catalog](https://github.com/pezzottoai/launcher-catalog), by Marco Montanari.**

The catalog of open-source applications installed by
[Rubigo](https://github.com/SimDamDev/rubigo).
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
- It installs from an official source: Flathub, winget-pkgs, the Microsoft Store, Homebrew, or the project's own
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
- `installers`: in order of preference. The launcher uses the first entry matching the user's
  platform and architecture whose tool (flatpak, winget, brew) is present.

### Installer kinds

| kind | fields | notes |
|---|---|---|
| `flatpak` | `ref`, `remote` (default `flathub`) | Linux only, installed per-user |
| `winget` | `package` | Windows only; a winget-pkgs id, or a Microsoft Store product id (`9P6B042JNK54`) |
| `homebrew` | `package`, `cask` (default `true`) | macOS (and Linux for formulae) |
| `download` | `format`, `url` + `sha256` (pinned file) and/or `github` {`repo`, `asset` regex} | handled by the launcher itself; `scripts/pin.py` fills `url`, `sha256`, `version` |

`download` formats: `appimage` and `binary` (single executable), `archive` (`.zip`/`.tar.gz`,
needs `exec` = path of the executable inside; `strip_root` drops a single top-level folder,
default `true`), `installer` (`.msi`/`.exe`/`.dmg`/`.pkg`/`.deb`, opened with the OS).

Any installer may set `run`: the argv used by the Launch button. `{dir}` expands to the install
directory of a `download` installer.

### Proven, early or sleeping

`scripts/maturity.py` says how settled each project is, into `maturity.json`, and
`build_index.py` copies it into the index:

- `proven`: at least 3 years old, and past version 1.0;
- `early`: the others. A good app perhaps, but nobody knows yet whether it will last;
- `sleeping`: the repository is archived, or nothing moved there for a year.

It says nothing about the quality of an app. Stars do not count: they can be bought. The start is
the creation of the GitHub repository, or a year from Wikidata for the projects that are older than
their repository or live elsewhere (`STARTED` in the script). The scheduled runs refresh it.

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
downloads.

### New releases

Every 3 hours the forge runs `scripts/update.py`. It moves a pin to a newer release only when that
release looks like the ones before it: online and unchanged for 24 hours, same repository, published
by the same accounts, files of a similar size with a digest, no new kind of script in the archive, a
build attestation if there was one, no published flaw, and no VirusTotal alert when the forge has a
`VT_API_KEY` secret. Nothing downloaded is run. A refused release leaves the app on its pinned version,
and `held.json` says why. After a look by hand, `scripts/pin.py <id>` and a pull request let it through,
for every system.

Who published a file is judged for each system on its own. When a stranger uploads the macOS file only,
Windows and Linux move and macOS keeps its pin; the app stays in `held.json` until macOS moves too. Any
other refusal stops the release for all the systems.

The launcher also learns what is not on offer yet: `pending.json` names the newest release that waits or
is blocked, `fixes.json` the pin that ended published flaws.

These checks stop a stolen account or a swapped file. They cannot prove that a program is harmless.

## Release notes

`notes.json` holds the last 3 stable versions of each app: number, date, a plain-text excerpt and a
link. `scripts/notes.py` collects them from GitHub releases, or from Flathub for the apps that have
none there, and never goes past the version pinned here. `build_index.py` checks them and copies
them into `index.json`, so the launcher shows them without asking GitHub. Run it after `pin.py`.

## Known security flaws

`advisories.json` holds the published flaws of the versions on offer. Once a day the forge runs
`scripts/advisories.py`, which reads the security advisories of each app's GitHub repository, and the
NVD for the apps named in the script. GitHub answers 60 calls an hour without a token, so the apps
take turns over two or three runs; `flaws_read.json` says when each one was last read. A flaw is kept only when its affected range is readable and
holds a version installed from here; the others are printed as "unclear", for a human to look at.
The launcher shows the flaws above the description. No flaw listed does not mean an app is safe: the
libraries inside the apps are not checked.

When flaws were published but nobody checked all of them against the version on offer, add
`"flaws_unchecked": true` to the file of the app: the launcher then says so instead of "No published
security flaw found". Delete it by hand once they are checked.

## Known problems

An app that does not work well on some systems, because of a bug that is not fixed yet, can stay in the
catalog and say so. Add `problems` to its file:

```json
"problems": [
  { "level": "partial", "platform": "windows",
    "text": "What the user may see, and what to do.",
    "url": "https://github.com/owner/repo/issues/1", "date": "2026-12-29" }
]
```

- `level`: `partial` when part of the app may not work, `broken` when the app may not work at all or crashes.
- `from`, `before`: the versions of Windows that have the bug, `before` not included, as in `26300.10251`.
  Leave both out when nobody can prove which versions have it, and say "on some computers" in `text`.
- `text`: what was tried and what was only read or reported must be clear.

The launcher warns on these systems only, and still installs the app. Rubigo 0.4.0 and older do not show
the warning: say the same in the `description` of the app while people still use them. A new version of
the app does not take the warning away: delete the entry by hand once the bug is fixed. A security flaw
does not go here.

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
2. Pin its downloads, then check it:
   ```sh
   pip install jsonschema
   python scripts/pin.py <id>
   python scripts/notes.py <id>
   python scripts/build_index.py --check-remote --enrich
   ```
3. Open a pull request. Don't commit `index.json` or `index.json.minisig`; CI rebuilds and signs them.
