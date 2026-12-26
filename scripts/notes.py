#!/usr/bin/env python3
"""Collect the release notes shown on each app's page and write notes.json.

For every app: those of the last 3 stable releases that say something, as plain text, from the GitHub
releases of the repository in its `github` block (or `source_code`), or else from its Flathub
AppStream data. No nightly, weekly, beta or release candidate. scripts/build_index.py copies
them into index.json as `releases`, so the launcher never asks GitHub itself.

Usage:
  scripts/notes.py                 # refresh every app
  scripts/notes.py <id> [<id>...]  # refresh only these apps

An app that cannot be read keeps its previous notes. Set GITHUB_TOKEN to avoid API rate limits.
"""
import argparse
import datetime
import html
import json
import pathlib
import re
import sys
import urllib.error

from build_index import _HtmlText
from pin import request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "notes.json"
KEEP = 3
MAX_CHARS = 1200
MIN_CHARS = 40
UNSTABLE = re.compile(r"nightly|weekly|alpha|beta|preview|canary|[-._]rc|[-._]dev", re.I)
# A repository that releases several products: only its desktop app is in the catalog.
OTHER_PRODUCT = re.compile(r"(web|browser|cli)-v", re.I)
# Sections about the files or the people, not about what changed: skipped up to the next heading.
SKIP = re.compile(r"^(downloads?|install(ation|ing|ers?)?|assets|checksums?|sha-?256.*|verif\w+.*|x86.*|arm.*|"
                  r"new contributors|contributors|full changelog|which (file|download).*)\b\W*$", re.I)
NOISE = re.compile(r"full changelog|^merge |^bump |^integration batch|installers are located|see the assets|download the \W*\.?(dmg|msi|deb|exe|zip|appimage)\b|^big thanks to @|^install: |^\W*$|"
                   r"^(ci|chore|test|tests|build|docs|refactor|style)(\([^)]*\))?!?:|^(\w+\()?nightly\)?:", re.I)


def plain(markdown):
    """Markdown as plain text: one line per paragraph or bullet, headings kept as short lines."""
    t = markdown.replace("\r\n", "\n")
    t = re.sub(r"<!--.*?-->|<table.*?</table>|```.*?```", "", t, flags=re.S | re.I)
    t = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)|!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = html.unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", t))
    lines, skip = [], 0
    for raw in t.split("\n"):
        line = re.sub(r"^(>\s*)+", "", raw.strip())
        head = re.match(r"(#{1,6})\s+(.*)", line)
        if head:
            level, title = len(head[1]), re.sub(r"[*_`#]+", "", head[2]).strip()
            if skip and level > skip:
                continue
            skip = level if SKIP.match(title) else 0
            if not skip and title:
                lines.append(("head", title))
            continue
        if skip or line.startswith("|") or re.fullmatch(r"[-=*_\s]{3,}", line):
            continue
        bullet = re.match(r"([-*+•]|\d+\.)\s+(.*)", line)
        text = bullet[2] if bullet else line
        text = re.sub(r"\s+by @[\w\[\]-]+(\s+in\s+\S+)?$", "", text)
        text = re.sub(r"\s*\((?:GH:?\s*)?#\d+(?:,\s*(?:GH:?\s*)?#\d+)*\)", "", text)
        text = re.sub(r"^#\d+\s+", "", text)
        text = re.sub(r"\*\*|__|`", "", text)
        text = re.sub(r"(?<!\w)[*_](\S[^*_]*)[*_](?!\w)", r"\1", text)
        text = re.sub(r"\s*https?://\S+", "", text).strip()
        if NOISE.search(text):
            continue
        lines.append(("item" if bullet else "text", text))
    out = []
    for i, (kind, text) in enumerate(lines):
        if kind == "head" and (i + 1 == len(lines) or lines[i + 1][0] == "head"):
            continue  # nothing left under this heading
        out.append("• " + text if kind == "item" else text)
    return "\n".join(out)


def excerpt(text):
    """The first whole lines, up to MAX_CHARS."""
    if len(text) <= MAX_CHARS:
        return text, False
    out, size = [], 0
    for line in text.split("\n"):
        if size + len(line) > MAX_CHARS:
            break
        out.append(line)
        size += len(line) + 1
    if not out:
        return text[:MAX_CHARS].rsplit(" ", 1)[0] + "…", True
    while len(out) > 1 and not out[-1].startswith("• ") and len(out[-1]) < 60:
        out.pop()  # a heading left alone at the end
    return "\n".join(out), True


def entry(version, date, text, url):
    if len(text) < MIN_CHARS:
        return None
    notes, cut = excerpt(text)
    e = {"version": version, "date": date, "notes": notes}
    if cut:
        e["truncated"] = True
    if url and url.startswith("https://"):
        e["url"] = url
    return e


def github_repo(app):
    for inst in app["installers"]:
        if "github" in inst:
            return inst["github"]["repo"]
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$", app["source_code"])
    return m[1] if m else None


def pinned_tag(app):
    """The release this catalog installs: newer ones are not on offer yet, so not shown."""
    return next((i["version"] for i in app["installers"] if "github" in i and i.get("version")), None)


def from_github(repo, pinned):
    found, stable, offered = [], 0, pinned is None
    for page in range(1, 6):
        with request(f"https://api.github.com/repos/{repo}/releases?per_page=50&page={page}") as r:
            releases = json.load(r)
        for rel in releases:
            offered = offered or rel["tag_name"] == pinned
            if not offered or rel["draft"] or rel["prerelease"] or UNSTABLE.search(rel["tag_name"]) \
                    or OTHER_PRODUCT.match(rel["tag_name"]):
                continue
            stable += 1
            if stable > KEEP:
                break  # older notes would pass for the latest news
            text = plain(rel["body"] or "")
            first, _, rest = text.partition("\n")
            if first.lower().replace("-", " ").endswith(rel["tag_name"].lower().lstrip("v")) and len(first) < 40:
                text = rest  # a title that only repeats the version
            e = entry(rel["tag_name"].removeprefix("desktop-"), rel["published_at"][:10], text, rel["html_url"])
            if e:
                found.append(e)
        if stable >= KEEP or len(releases) < 50:
            break
    return sorted(found, key=lambda e: e["date"], reverse=True)[:KEEP]


def from_flathub(app):
    ref = next((i["ref"] for i in app["installers"]
                if i["kind"] == "flatpak" and i.get("remote", "flathub") == "flathub"), None)
    if not ref:
        return []
    with request(f"https://flathub.org/api/v2/appstream/{ref}", accept="application/json") as r:
        releases = json.load(r).get("releases") or []
    found = []
    for rel in releases:
        if rel.get("type", "stable") != "stable" or UNSTABLE.search(rel["version"]) or not rel.get("timestamp"):
            continue
        p = _HtmlText()
        p.feed(rel.get("description") or "")
        date = datetime.datetime.fromtimestamp(int(rel["timestamp"]), datetime.timezone.utc).date().isoformat()
        e = entry(rel["version"], date, re.sub(r"\n{2,}", "\n", p.text()), rel.get("url"))
        if e:
            found.append(e)
    return found[:KEEP]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="app ids (default: all)")
    args = ap.parse_args()
    paths = [ROOT / "apps" / f"{i}.json" for i in args.ids] or sorted((ROOT / "apps").glob("*.json"))
    notes = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    failed = 0
    for path in paths:
        app = json.loads(path.read_text(encoding="utf-8"))
        repo = github_repo(app)
        try:
            found = (from_github(repo, pinned_tag(app)) if repo else []) or from_flathub(app)
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            print(f"{path.stem}: {e}, previous notes kept", file=sys.stderr)
            failed += 1
            continue
        if found:
            notes[app["id"]] = found
        else:
            notes.pop(app["id"], None)
        print(f"{path.stem}: {', '.join(e['version'] for e in found) or 'no notes'}")
    known = {p.stem for p in (ROOT / "apps").glob("*.json")}
    notes = {k: notes[k] for k in sorted(notes) if k in known}
    OUT.write_text(json.dumps(notes, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(notes)} apps with notes, {OUT.stat().st_size // 1024} KB")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
