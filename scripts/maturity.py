#!/usr/bin/env python3
"""Say how settled each project is, into maturity.json: proven, early or sleeping.

  sleeping  the repository is archived, or nothing moved there for a year
  proven    at least 3 years old, and past version 1.0
  early     the others: a good app perhaps, but nobody knows yet whether it will last

It says nothing about the quality of an app, and stars do not count: they can be bought.

The start is the creation of the GitHub repository, unless STARTED knows better: many projects are
older than their repository, or live elsewhere.

Usage: scripts/maturity.py
The repositories are read many at a time through the search of GitHub, which has a limit of its own:
the 60 calls an hour stay for the flaws and the new releases. An app that cannot be read keeps its
previous answer.
"""
import datetime
import json
import pathlib
import re
import sys
import urllib.parse

import advisories

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "maturity.json"
PROVEN_YEARS = 3
SLEEPING_DAYS = 365
IN_ONE_CALL = 30
# Year the project started, from Wikidata (inception or first publication), read on 2026-12-27 and 2026-12-29.
STARTED = {
    "org.7-zip.7-Zip": "1999",
    "org.audacityteam.Audacity": "2000",
    "org.blender.Blender": "1998",
    "org.freecad.FreeCAD": "2002",
    "org.gimp.GIMP": "1995",
    "fr.handbrake.ghb": "2003",
    "org.inkscape.Inkscape": "2003",
    "org.openstreetmap.josm": "2005",
    "org.kde.krita": "2005",
    "org.libreoffice.LibreOffice": "2010",
    "org.bunkus.mkvtoolnix-gui": "2003",
    "org.mozilla.thunderbird": "2003",
    "org.qgis.qgis": "2002",
    "org.stellarium.Stellarium": "2001",
    "org.sumatrapdfreader.SumatraPDF": "2006",
    "org.videolan.VLC": "2001",
    "org.zotero.Zotero": "2006",
    "org.mozilla.firefox": "2002",
    "org.wireshark.Wireshark": "1998",
    "net.winscp.WinSCP": "2000",
    "uk.org.greenend.chiark.sgtatham.putty": "1998",
}


def level(since, version, today, archived=False, last=None):
    """`since` and `last` start with a year, `version` is the text of the newest release, or None."""
    if archived or (last and (today - datetime.date.fromisoformat(last[:10])).days > SLEEPING_DAYS):
        return "sleeping"
    y, m = int(since[:4]), int(since[5:7] or 1)
    years = today.year - y - (today.month < m)
    v = advisories.version(version)
    return "proven" if years >= PROVEN_YEARS and (v is None or v[0] >= 1) else "early"


def newest(app, notes):
    if notes.get(app["id"]):
        return notes[app["id"]][0]["version"]
    return next((i["version"] for i in app["installers"] if i.get("version")), None)


def repo_of(app):
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$", app["source_code"])
    return m[1] if m else None


def repositories(names):
    """{name: what GitHub says of it}, without those that cannot be read."""
    found = {}
    for n in range(0, len(names), IN_ONE_CALL):
        query = " ".join([*(f"repo:{r}" for r in names[n:n + IN_ONE_CALL]), "fork:true"])
        try:
            page = advisories.get("https://api.github.com/search/repositories?per_page=100&q=" + urllib.parse.quote(query, safe=""))
            found |= {r["full_name"].lower(): r for r in page["items"]}
        except Exception as e:  # network, limit: each one on its own below
            print(f"search: {e!r}", file=sys.stderr)
    out = {}
    for name in names:
        try:  # the search does not know a repository by its former name
            out[name] = found.get(name.lower()) or advisories.get(f"https://api.github.com/repos/{name}")
        except Exception as e:
            print(f"{name}: {e!r}", file=sys.stderr)
    return out


def look(app, notes, today, repos):
    name = repo_of(app)
    repo = repos[name] if name else {}
    since = STARTED.get(app["id"]) or repo.get("created_at", "")[:7]
    if not since:
        return None
    return {"level": level(since, newest(app, notes), today, repo.get("archived", False), repo.get("pushed_at")),
            "since": since}


def main():
    def load(p):
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    old, notes, out = load(OUT), load(ROOT / "notes.json"), {}
    today = datetime.date.today()
    apps, missed = [load(p) for p in sorted((ROOT / "apps").glob("*.json"))], 0
    repos = repositories(sorted({repo_of(a) for a in apps} - {None}))
    for app in apps:
        try:
            found = look(app, notes, today, repos)
        except KeyError:
            print(f"{app['id']}: not read, keeping the previous answer", file=sys.stderr)
            missed += 1
            found = old.get(app["id"])
        if found:
            out[app["id"]] = found
        else:
            print(f"{app['id']}: start unknown, add it to STARTED", file=sys.stderr)
    OUT.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"maturity.json: {len(out)} apps, {missed} not read")


if __name__ == "__main__":
    main()
