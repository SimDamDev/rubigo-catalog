#!/usr/bin/env python3
"""Say how settled each project is, into maturity.json: proven, early or sleeping.

  sleeping  the repository is archived, or nothing moved there for a year
  proven    at least 3 years old, and past version 1.0
  early     the others: a good app perhaps, but nobody knows yet whether it will last

It says nothing about the quality of an app, and stars do not count: they can be bought.

The start is the creation of the GitHub repository, unless STARTED knows better: many projects are
older than their repository, or live elsewhere.

Usage: scripts/maturity.py
Set GITHUB_TOKEN to avoid API rate limits. An app that cannot be read keeps its previous answer.
"""
import datetime
import json
import pathlib
import re
import sys

import advisories

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "maturity.json"
PROVEN_YEARS = 3
SLEEPING_DAYS = 365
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


def look(app, notes, today):
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$", app["source_code"])
    repo = advisories.get(f"https://api.github.com/repos/{m[1]}") if m else {}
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
    for path in sorted((ROOT / "apps").glob("*.json")):
        app = load(path)
        try:
            found = look(app, notes, today)
        except Exception as e:  # network, API limit: keep what is known
            print(f"{app['id']}: {e}, keeping the previous answer", file=sys.stderr)
            found = old.get(app["id"])
        if found:
            out[app["id"]] = found
        else:
            print(f"{app['id']}: start unknown, add it to STARTED", file=sys.stderr)
    OUT.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"maturity.json: {len(out)} apps")


if __name__ == "__main__":
    main()
