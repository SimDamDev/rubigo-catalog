#!/usr/bin/env python3
"""Validate the catalog and write index.json.

Usage:
  scripts/build_index.py                 # validate + write index.json (sign it with scripts/sign_index.py)
  scripts/build_index.py --check         # validate only
  scripts/build_index.py --check-remote  # also verify flatpak/winget/homebrew ids and GitHub release assets online
  scripts/build_index.py --enrich        # fill missing icon/description in index.json from Flathub AppStream data

Full JSON Schema validation runs when the `jsonschema` package is installed
(pip install jsonschema); otherwise only the built-in checks below run.
"""
import argparse
import datetime
import html.parser
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLATFORMS = {"linux", "windows", "macos"}
KINDS = {"flatpak", "winget", "homebrew", "download"}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def builtin_checks(app, fname, topic_ids):
    errs = []
    if app.get("id") + ".json" != fname:
        errs.append(f"file name must be {app.get('id')}.json")
    for t in app.get("topics", []):
        if t not in topic_ids:
            errs.append(f"unknown topic '{t}'")
    for i, inst in enumerate(app.get("installers", [])):
        where = f"installers[{i}]"
        if inst.get("platform") not in PLATFORMS:
            errs.append(f"{where}: bad platform")
        kind = inst.get("kind")
        if kind not in KINDS:
            errs.append(f"{where}: bad kind")
        if kind == "download":
            if "url" not in inst and "github" not in inst:
                errs.append(f"{where}: needs url and/or github")
            if app.get("certified") and not ("url" in inst and "sha256" in inst):
                errs.append(f"{where}: a certified app must pin url + sha256 on every download (run scripts/pin.py)")
            if "url" in inst and not re.fullmatch(r"[0-9a-f]{64}", inst.get("sha256", "")):
                errs.append(f"{where}: pinned url needs sha256")
            if "github" in inst:
                try:
                    re.compile(inst["github"]["asset"])
                except re.error as e:
                    errs.append(f"{where}: bad asset regex: {e}")
            if inst.get("format") == "archive" and "exec" not in inst:
                errs.append(f"{where}: archive needs exec")
    return errs


def problems_checks(app):
    """`problems` is written by hand, and a wrong version would hide the warning without a word."""
    errs = [] if app.get("flaws_unchecked", True) is True else ["flaws_unchecked: true, or leave it out"]
    for i, p in enumerate(app.get("problems", [])):
        where = f"problems[{i}]"
        if set(p) - {"level", "platform", "from", "before", "text", "url", "date"}:
            errs.append(f"{where}: bad fields")
        if p.get("level") not in ("partial", "broken"):
            errs.append(f"{where}: level must be partial or broken")
        if p.get("platform") not in {inst.get("platform") for inst in app.get("installers", [])}:
            errs.append(f"{where}: the app does not install on this platform")
        bounds = [p[k] for k in ("from", "before") if k in p]
        if bounds and p.get("platform") != "windows":
            errs.append(f"{where}: from and before are versions of Windows")
        if not all(re.fullmatch(r"[0-9]{5}\.[0-9]{1,6}", str(b)) for b in bounds):
            errs.append(f"{where}: a version of Windows looks like 26300.10251")
        elif len(bounds) == 2 and [int(n) for n in bounds[0].split(".")] >= [int(n) for n in bounds[1].split(".")]:
            errs.append(f"{where}: from must come before before")
        if not 0 < len(p.get("text", "")) <= 400:
            errs.append(f"{where}: text empty or too long")
        if not p.get("url", "").startswith("https://"):
            errs.append(f"{where}: url must be https")
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", p.get("date", "")):
            errs.append(f"{where}: bad date")
    return errs


def http_ok(url):
    headers = {"User-Agent": "rubigo-catalog"}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200, r.read()
    except urllib.error.HTTPError as e:
        return False, str(e).encode()
    except urllib.error.URLError as e:
        return False, str(e).encode()


def pin_checks(inst):
    """A pinned file: look at its own release. The latest one may be of another product of the same repository."""
    gh, tag, name = inst["github"], inst["version"], urllib.parse.unquote(inst["url"].rsplit("/", 1)[1])
    ok, body = http_ok(f"https://api.github.com/repos/{gh['repo']}/releases/tags/{urllib.parse.quote(tag, safe='')}")
    if not ok:
        return [f"no release {tag} in {gh['repo']}"]
    asset = next((a for a in json.loads(body).get("assets", []) if a["name"] == name), None)
    if not asset:
        return [f"{name} is not in the release {tag} of {gh['repo']}"]
    errs = []
    if asset.get("digest") and "sha256" in inst and asset["digest"] != f"sha256:{inst['sha256']}":
        errs.append(f"{name} of {gh['repo']} {tag} is now another file than the pinned one")
    if not re.search(gh["asset"], name):
        errs.append(f"{name} does not match {gh['asset']}: newer releases would not be found")
    return errs


def remote_checks(app):
    errs = []
    for i, inst in enumerate(app["installers"]):
        where = f"installers[{i}]"
        kind = inst["kind"]
        if kind == "flatpak" and inst.get("remote", "flathub") == "flathub":
            ok, _ = http_ok(f"https://flathub.org/api/v2/appstream/{inst['ref']}")
            if not ok:
                errs.append(f"{where}: flatpak ref {inst['ref']} not on Flathub")
        elif kind == "winget":
            pkg = inst["package"]
            if re.fullmatch(r"9[0-9A-Z]{11}", pkg):  # a Microsoft Store product: winget installs it by this id
                ok, _ = http_ok(f"https://storeedgefd.dsx.mp.microsoft.com/v9.0/packageManifests/{pkg}")
                if not ok:
                    errs.append(f"{where}: {pkg} not in the Microsoft Store")
                continue
            path = "/".join([pkg[0].lower(), *pkg.split(".")])
            ok, _ = http_ok(f"https://api.github.com/repos/microsoft/winget-pkgs/contents/manifests/{path}")
            if not ok:
                errs.append(f"{where}: winget package {pkg} not in winget-pkgs")
        elif kind == "homebrew":
            what = "cask" if inst.get("cask", True) else "formula"
            parts = inst["package"].split("/")
            if len(parts) == 3:  # third-party tap: user/tap/name -> github.com/user/homebrew-tap
                user, tap, name = parts
                folder = "Casks" if what == "cask" else "Formula"
                ok, _ = http_ok(f"https://api.github.com/repos/{user}/homebrew-{tap}/contents/{folder}/{name}.rb")
            else:
                ok, _ = http_ok(f"https://formulae.brew.sh/api/{what}/{inst['package']}.json")
            if not ok:
                errs.append(f"{where}: homebrew {what} {inst['package']} not found")
        elif kind == "download" and "github" in inst:
            gh = inst["github"]
            if "url" in inst and inst.get("version"):
                errs += [f"{where}: {e}" for e in pin_checks(inst)]
                continue
            ok, body = http_ok(f"https://api.github.com/repos/{gh['repo']}/releases/latest")
            if not ok:
                errs.append(f"{where}: no latest release for {gh['repo']}")
                continue
            names = [a["name"] for a in json.loads(body).get("assets", [])]
            if not any(re.search(gh["asset"], n) for n in names):
                errs.append(f"{where}: no asset of {gh['repo']} matches {gh['asset']}")
    return errs


def notes_checks(notes, app_ids):
    """notes.json comes from other people's releases: check it before it is signed."""
    errs = []
    for app_id, entries in notes.items():
        if app_id not in app_ids:
            errs.append(f"unknown app '{app_id}'")
        if not 1 <= len(entries) <= 3:
            errs.append(f"{app_id}: 1 to 3 releases expected")
        for e in entries:
            where = f"{app_id} {e.get('version')}"
            if set(e) - {"version", "date", "notes", "truncated", "url"} or not e.get("version"):
                errs.append(f"{where}: bad fields")
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", e.get("date", "")):
                errs.append(f"{where}: bad date")
            if not 0 < len(e.get("notes", "")) <= 1300:
                errs.append(f"{where}: notes empty or too long")
            if "url" in e and not e["url"].startswith("https://"):
                errs.append(f"{where}: url must be https")
    return errs


def flaws_checks(flaws, app_ids):
    """advisories.json quotes other people's reports: check it before it is signed."""
    errs = []
    for app_id, entries in flaws.items():
        if app_id not in app_ids:
            errs.append(f"unknown app '{app_id}'")
        if not 1 <= len(entries) <= 20:
            errs.append(f"{app_id}: 1 to 20 flaws expected")
        for e in entries:
            where = f"{app_id} {e.get('id')}"
            if set(e) - {"id", "severity", "date", "url", "versions", "fixed"} or not e.get("versions"):
                errs.append(f"{where}: bad fields")
            if not re.fullmatch(r"(CVE|GHSA)-[0-9a-z-]+", e.get("id", "")):
                errs.append(f"{where}: bad id")
            if e.get("severity") not in ("critical", "high", "medium", "low"):
                errs.append(f"{where}: bad severity")
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", e.get("date", "")):
                errs.append(f"{where}: bad date")
            if len(e.get("fixed", "")) > 40:
                errs.append(f"{where}: fixed is too long")
            if not e.get("url", "").startswith(("https://github.com/", "https://nvd.nist.gov/")):
                errs.append(f"{where}: unexpected address")
    return errs


def outlook_checks(pending, fixes, app_ids):
    """pending.json and fixes.json (update.py) hold version names chosen by other people."""
    errs = [f"pending.json or fixes.json: unknown app '{i}'" for i in {*pending, *fixes} - app_ids]
    for app_id, e in [*pending.items(), *fixes.items()]:
        if not re.fullmatch(r"[\w.+-]{1,40}", e.get("version", "")):
            errs.append(f"{app_id}: bad version")
    for app_id, e in pending.items():
        ok = {"waiting": {"version", "state", "ready"}, "blocked": {"version", "state"}}.get(e.get("state"))
        if set(e) != ok or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", e.get("ready", "2026-01-01T00:00:00Z")):
            errs.append(f"pending.json: {app_id}: bad entry")
    for app_id, e in fixes.items():
        if set(e) != {"version", "flaws"} or not all(re.fullmatch(r"(CVE|GHSA)-[0-9a-z-]+", f) for f in e["flaws"]):
            errs.append(f"fixes.json: {app_id}: bad entry")
    return errs


class _HtmlText(html.parser.HTMLParser):
    """AppStream descriptions are a small HTML subset: <p>, <ul>/<ol>, <li>, <em>, <code>."""

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.parts.append("\n\n")
        elif tag == "li":
            self.parts.append("\n• ")

    def handle_data(self, data):
        self.parts.append(" ".join(data.split()) if data.strip() else "")

    def text(self):
        paras = "".join(self.parts).split("\n\n")
        return "\n\n".join(p.strip() for p in paras if p.strip())


def rubigo_checks(rel):
    """Return the errors in rubigo.json: the release of the launcher itself (release.py)."""
    errs = []
    if set(rel) != {"version", "page", "files"}:
        return ["needs version, page and files"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", rel["version"]):
        errs.append(f"version {rel['version']!r} is not x.y.z")
    base = "https://github.com/SimDamDev/rubigo/releases/"
    if rel["page"] != f"{base}tag/v{rel['version']}":
        errs.append("page is not the page of this version")
    for f in rel["files"]:
        if set(f) != {"platform", "arch", "url", "sha256"}:
            errs.append(f"{f}: needs platform, arch, url and sha256")
        elif not f["url"].startswith(f"{base}download/v{rel['version']}/"):
            errs.append(f"{f['url']}: not a file of this version")
        elif not re.fullmatch(r"[0-9a-f]{64}", f["sha256"]):
            errs.append(f"{f['url']}: sha256 must be 64 lowercase hex digits")
    return errs


def enrich(app):
    """Fill icon/description from Flathub when the manifest has none (index.json only)."""
    if app.get("icon") and app.get("description"):
        return
    ref = next((i["ref"] for i in app["installers"]
                if i["kind"] == "flatpak" and i.get("remote", "flathub") == "flathub"), None)
    if not ref:
        return
    ok, body = http_ok(f"https://flathub.org/api/v2/appstream/{ref}")
    if not ok:
        return
    meta = json.loads(body)
    if not app.get("icon") and meta.get("icon"):
        app["icon"] = meta["icon"]
    if not app.get("description") and meta.get("description"):
        p = _HtmlText()
        p.feed(meta["description"])
        app["description"] = p.text()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="validate only, do not write index.json")
    ap.add_argument("--check-remote", action="store_true", help="verify package ids and release assets online")
    ap.add_argument("--enrich", action="store_true", help="fill missing icon/description from Flathub")
    args = ap.parse_args()

    topics = load(ROOT / "topics.json")
    topic_ids = {t["id"] for t in topics["topics"]}
    try:
        import jsonschema
        validator = jsonschema.Draft202012Validator(load(ROOT / "schema" / "app.schema.json"))
    except ImportError:
        validator = None
        print("note: jsonschema not installed, running built-in checks only", file=sys.stderr)

    apps, failed = [], False
    for path in sorted((ROOT / "apps").glob("*.json")):
        app = load(path)
        errs = builtin_checks(app, path.name, topic_ids) + problems_checks(app)
        if validator:
            errs += [f"{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in validator.iter_errors(app)]
        if args.check_remote and not errs:
            errs += remote_checks(app)
        for e in errs:
            print(f"{path.relative_to(ROOT)}: {e}", file=sys.stderr)
        failed |= bool(errs)
        app.pop("$schema", None)
        if args.enrich and not errs:
            enrich(app)
        apps.append(app)

    notes_file = ROOT / "notes.json"
    notes = load(notes_file) if notes_file.exists() else {}
    for e in notes_checks(notes, {a["id"] for a in apps}):
        print(f"notes.json: {e}", file=sys.stderr)
        failed = True
    flaws_file = ROOT / "advisories.json"
    flaws = load(flaws_file) if flaws_file.exists() else {}
    for e in flaws_checks(flaws, {a["id"] for a in apps}):
        print(f"advisories.json: {e}", file=sys.stderr)
        failed = True
    maturity_file = ROOT / "maturity.json"
    maturity = load(maturity_file) if maturity_file.exists() else {}
    for k, v in maturity.items():
        if v["level"] not in ("proven", "early", "sleeping") or not re.fullmatch(r"\d{4}(-\d{2})?", v["since"]):
            print(f"maturity.json: {k}: bad entry", file=sys.stderr)
            failed = True
    pending = load(ROOT / "pending.json") if (ROOT / "pending.json").exists() else {}
    fixes = load(ROOT / "fixes.json") if (ROOT / "fixes.json").exists() else {}
    for e in outlook_checks(pending, fixes, {a["id"] for a in apps}):
        print(e, file=sys.stderr)
        failed = True
    rubigo_file = ROOT / "rubigo.json"
    rubigo = load(rubigo_file) if rubigo_file.exists() else None
    for e in rubigo_checks(rubigo) if rubigo else []:
        print(f"rubigo.json: {e}", file=sys.stderr)
        failed = True
    if failed:
        sys.exit(1)
    for app in apps:
        if app["id"] in flaws:
            app["flaws"] = flaws[app["id"]]
        if app["id"] in maturity:
            app["maturity"] = maturity[app["id"]]
        if app["id"] in notes:
            app["releases"] = notes[app["id"]]
        if app["id"] in pending:
            app["pending"] = pending[app["id"]]
        if app["id"] in fixes:
            app["fix"] = fixes[app["id"]]
    apps.sort(key=lambda a: a["name"].lower())
    print(f"{len(apps)} apps OK")
    if not args.check:
        out = ROOT / "index.json"
        try:
            old = load(out)
        except (OSError, ValueError):
            old = {}
        if (old.get("topics"), old.get("apps"), old.get("rubigo")) == (topics["topics"], apps, rubigo):
            print("index.json unchanged")
            return
        index = {
            "schema_version": 1,
            "generated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "topics": topics["topics"],
            "apps": apps,
        }
        if rubigo:
            index["rubigo"] = rubigo
        out.write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("wrote index.json")


if __name__ == "__main__":
    main()
