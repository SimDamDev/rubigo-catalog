#!/usr/bin/env python3
"""Move the pins to newer upstream releases, but only to the ones that pass every check below.

A stolen GitHub account can publish a trapped release. No script can prove that a release is
harmless; this one refuses what does not look like the releases that came before. For each app the
pinned release is the reference, and the newest release that passes is pinned:

  age        every file has been online, unchanged, for DELAY_HOURS (a file replaced later starts again)
  repo       the repository was not renamed or given away, and still holds the pinned release
  people     published and uploaded by accounts that published or uploaded the pinned release; judged for
             each system on its own: a system with a file from a stranger keeps its pin, the others go on
  files      every installer finds its file, with a digest from GitHub
  size       each file is between half and twice the size of the pinned one
  archive    a .zip or .tar.gz still holds `exec`, no path that leaves its folder, and no new kind of script
  build      if the pinned file has a GitHub build attestation, the new one has one too
  flaws      no published advisory names the new version
  virustotal no more alerts than VT_MAX, when VT_API_KEY is set; without the key, the check is skipped

Any other refusal stops the release for every system. A refused release changes nothing: the app keeps
its pin, and held.json says why, for a human (the homelab opens an issue for each entry). An app stays in
held.json as long as one of its systems is held back.
Nothing that is downloaded is ever run.

Two more files feed the launcher, which tells people whether to update:
  pending.json  the newest release that is not on offer: "waiting" until `ready`, or "blocked"
  fixes.json    the pin that ended published flaws of the pin before it, with their names

Usage:
  scripts/update.py                     # every app
  scripts/update.py --dry-run [<id>…]   # say what would happen, change nothing
"""
import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
import zipfile

import advisories
from notes import OTHER_PRODUCT, UNSTABLE
from pin import APP_ORDER, INSTALLER_ORDER, ordered, request

ROOT = pathlib.Path(__file__).resolve().parent.parent
HELD = ROOT / "held.json"
PENDING = ROOT / "pending.json"
FIXES = ROOT / "fixes.json"
DELAY_HOURS = 24
VT_MAX = 2  # one or two engines out of seventy cry wolf on almost every small unsigned program
MAX_BYTES = 600 << 20
SCRIPTS = {".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".wsf", ".hta", ".scr", ".lnk", ".pif", ".com", ".reg", ".msi", ".jar"}


class Refused(Exception):
    """This release must not be pinned. `rule` is one of the words of the list above."""

    def __init__(self, rule, why):
        super().__init__(why)
        self.rule = rule


class OutOfCalls(Exception):
    """GitHub answers no more: stop here, the next run goes on."""


def api(path):
    try:
        with request(f"https://api.github.com/{path}") as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise OutOfCalls from e
        raise


def latest_tag(repo):
    """The tag behind /releases/latest, read from the redirect: it does not use up API calls."""
    with request(f"https://github.com/{repo}/releases/latest", accept="text/html") as r:
        m = re.search(r"/releases/tag/([^/?#]+)$", r.url)
    return urllib.request.unquote(m[1]) if m else None


def when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def asset_for(rel, inst):
    return next((a for a in rel["assets"] if re.search(inst["github"]["asset"], a["name"])), None)


def people(rel, assets):
    return {rel["author"]["login"]} | {a["uploader"]["login"] for a in assets}


def oldest(insts):
    """The oldest pin: the systems of one app are not all on the same release when one is held back."""
    return min((i["version"] for i in insts if i.get("version")), key=lambda v: advisories.version(v) or ())


def strangers(olds, rel, insts):
    """{system: accounts that published it now, and did not publish the release that this system has}."""
    found = {}
    for system in sorted({i["platform"] for i in insts}):
        now, before = set(), set()
        for i in (i for i in insts if i["platform"] == system):
            now |= people(rel, filter(None, [asset_for(rel, i)]))
            before |= people(olds[i["version"]], [asset_for(olds[i["version"]], i)])
        if now - before:
            found[system] = now - before
    return found


def candidates(releases, old, insts):
    """Newer stable releases that carry all the files, newest first."""
    base = advisories.version(old["tag_name"])
    found = []
    for rel in releases:
        v = advisories.version(rel["tag_name"])
        if (rel["draft"] or rel["prerelease"] or UNSTABLE.search(rel["tag_name"]) or OTHER_PRODUCT.match(rel["tag_name"])
                or not v or not base or v <= base):
            continue
        found.append((v, rel))
    return [rel for _, rel in sorted(found, key=lambda x: x[0], reverse=True)]


def ready(rel, insts):
    """When this release, if its files stay the same, is old enough."""
    dates = [rel["published_at"]] + [a["updated_at"] for a in (asset_for(rel, i) for i in insts) if a]
    return max(map(when, dates)) + datetime.timedelta(hours=DELAY_HOURS)


def old_enough(rel, insts, now):
    return now >= ready(rel, insts)


def read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write(path, entries, known):
    entries = {k: entries[k] for k in sorted(entries) if k in known}
    path.write_text(json.dumps(entries, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def check_release(repo, olds, rel, insts):
    """The checks that need nothing but the descriptions of the releases; `olds` holds the pinned ones, by
    version. Returns the files to pin, and why some systems are left out (None when they all pass)."""
    home = f"https://github.com/{repo}/releases/".lower()
    if not rel["html_url"].lower().startswith(home):
        raise Refused("repo", "the repository moved to another name or owner")
    for i in insts:  # also for a system that is left out below: this is the mark of a stolen account
        before = asset_for(olds[i["version"]], i)
        if not before:
            raise Refused("files", f"the pinned release lost the file that matches {i['github']['asset']}")
        if (before.get("digest") or "sha256:" + i["sha256"]) != "sha256:" + i["sha256"]:
            raise Refused("files", f"{before['name']}: the pinned file itself was replaced upstream")
    left, new = None, strangers(olds, rel, insts)
    if new:
        left = (f"{', '.join(new)}: published by {', '.join(sorted(set().union(*new.values())))}, "
                "who did not publish the pinned release")
        insts = [i for i in insts if i["platform"] not in new]
        if not insts:
            raise Refused("people", left)
    pairs = []
    for i in insts:
        before, after = asset_for(olds[i["version"]], i), asset_for(rel, i)
        if not after:
            raise Refused("files", f"no file matches {i['github']['asset']}")
        if after["state"] != "uploaded" or not re.fullmatch(r"sha256:[0-9a-f]{64}", after.get("digest") or ""):
            raise Refused("files", f"{after['name']}: no digest from GitHub")
        if not after["browser_download_url"].lower().startswith(home):
            raise Refused("files", f"{after['name']}: not a file of this repository")
        if not before["size"] / 2 <= after["size"] <= before["size"] * 2:
            raise Refused("size", f"{after['name']}: {after['size'] >> 20} MB, was {before['size'] >> 20} MB")
        pairs.append((i, before, after))
    return pairs, left


def download(url, sha, folder):
    """The file, only if it is the one that was announced."""
    h, size = hashlib.sha256(), 0
    path = pathlib.Path(folder) / sha
    with request(url, accept="application/octet-stream") as r, open(path, "wb") as f:
        while chunk := r.read(1 << 20):
            size += len(chunk)
            if size > MAX_BYTES:
                raise Refused("archive", "file too big to look into")
            h.update(chunk)
            f.write(chunk)
    if h.hexdigest() != sha:
        raise Refused("files", "the file is not the one its digest announces")
    return path


def listing(path):
    """Names in the archive; nothing is unpacked."""
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                return [n.replace("\\", "/") for n in z.namelist()]
        with tarfile.open(path) as t:
            return t.getnames()
    except (zipfile.BadZipFile, tarfile.TarError, OSError) as e:
        raise Refused("archive", "unreadable archive") from e


def check_listing(before, after, exec_name):
    for n in after:
        if n.startswith("/") or re.match(r"[A-Za-z]:", n) or ".." in n.split("/"):
            raise Refused("archive", f"the archive writes outside its folder: {n[:80]}")
    if not any(n.removeprefix("./") == exec_name or n.removeprefix("./").endswith("/" + exec_name) for n in after):
        raise Refused("archive", f"{exec_name} is not in the archive any more")
    kinds = lambda names: {pathlib.PurePosixPath(n).suffix.lower() for n in names} & SCRIPTS
    if new := kinds(after) - kinds(before):
        raise Refused("archive", f"the archive now holds {', '.join(sorted(new))} files")


def attested(repo, sha):
    try:
        return bool(api(f"repos/{repo}/attestations/sha256:{sha}")["attestations"])
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def check_flaws(repo, tag):
    for flaw, hit, _, _ in advisories.from_github(repo, {tag}):
        if hit:
            raise Refused("flaws", f"{flaw['id']} names this version")


def virustotal(sha):
    """How many engines call this file malicious; None when VirusTotal does not know it."""
    req = urllib.request.Request(f"https://www.virustotal.com/api/v3/files/{sha}", headers={"x-apikey": os.environ["VT_API_KEY"]})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)["data"]["attributes"]["last_analysis_stats"]["malicious"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def check_content(repo, rel, pairs):
    """The checks that cost calls and downloads: only for a release that passed the others."""
    if attested(repo, pairs[0][0]["sha256"]) and not attested(repo, pairs[0][2]["digest"][7:]):
        raise Refused("build", "no build attestation, the pinned release had one")
    check_flaws(repo, rel["tag_name"])
    for i, before, after in pairs:
        if os.environ.get("VT_API_KEY") and (virustotal(after["digest"][7:]) or 0) > VT_MAX:
            raise Refused("virustotal", f"{after['name']}: VirusTotal alerts")
        if i.get("format") == "archive":
            with tempfile.TemporaryDirectory() as d:
                check_listing(listing(download(before["browser_download_url"], i["sha256"], d)),
                              listing(download(after["browser_download_url"], after["digest"][7:], d)), i["exec"])


def look(app, now):
    """(release, pairs, why, pending): the release to pin, or None; why the newest one old enough was
    refused, for the whole app or for some systems; and the newest release that stays out of the catalog."""
    insts = [i for i in app["installers"] if i["kind"] == "download" and "github" in i and i.get("version")]
    repos, pins = {i["github"]["repo"] for i in insts}, {i["version"] for i in insts}
    if not insts:
        return None, None, None, None
    if len(repos) > 1:
        return None, None, (None, "manual", "several repositories: by hand"), None
    repo = repos.pop()
    if pins == {latest_tag(repo)}:
        return None, None, None, None
    releases = api(f"repos/{repo}/releases?per_page=100")
    olds = {r["tag_name"]: r for r in releases if r["tag_name"] in pins}
    if gone := pins - set(olds):
        return None, None, (None, "repo", f"the pinned release {', '.join(sorted(gone))} is gone upstream"), None
    why = pending = None
    for rel in candidates(releases, olds[oldest(insts)], insts):
        behind = [i for i in insts if advisories.version(i["version"]) < advisories.version(rel["tag_name"])]
        if not old_enough(rel, behind, now):
            print(f"{app['id']}: {rel['tag_name']} is less than {DELAY_HOURS} h old, wait")
            pending = pending or {"version": rel["tag_name"], "state": "waiting",
                                  "ready": ready(rel, behind).strftime("%Y-%m-%dT%H:%M:%SZ")}
            continue
        try:
            pairs, left = check_release(repo, olds, rel, behind)
            check_content(repo, rel, pairs)
            if left:
                why = why or (rel["tag_name"], "people", left)
                pending = pending or {"version": rel["tag_name"], "state": "blocked"}
            return rel, pairs, why, pending
        except Refused as e:
            why = why or (rel["tag_name"], e.rule, str(e))
            pending = pending or {"version": rel["tag_name"], "state": "blocked"}
    return None, None, why, pending


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("ids", nargs="*")
    args = ap.parse_args()
    now = datetime.datetime.now(datetime.timezone.utc)
    held, waiting, fixes, flaws = read(HELD), read(PENDING), read(FIXES), read(advisories.OUT)
    known, moved = {p.stem for p in (ROOT / "apps").glob("*.json")}, []
    if not os.environ.get("VT_API_KEY"):
        print("no VT_API_KEY: VirusTotal is not asked")
    for app_id in args.ids or sorted(known):
        path = ROOT / "apps" / f"{app_id}.json"
        app = json.loads(path.read_text(encoding="utf-8"))
        try:
            rel, pairs, why, pending = look(app, now)
        except OutOfCalls:
            print("GitHub answers no more calls for now: the other apps wait for the next run", file=sys.stderr)
            break
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
            print(f"{app_id}: {type(e).__name__} {e}, kept as it is", file=sys.stderr)
            continue
        held.pop(app_id, None)
        waiting.pop(app_id, None)
        if pending:
            waiting[app_id] = pending
        if rel:
            before = {i["version"] for i, _, _ in pairs}
            print(f"{app_id}: {', '.join(sorted(before))} -> {rel['tag_name']} passes"
                  f" ({', '.join(sorted({i['platform'] for i, _, _ in pairs}))})")
            moved.append(app_id)
            ended = [f["id"] for f in flaws.get(app_id, []) if before & set(f["versions"])]
            if ended:  # check_flaws has made sure that the new version has none
                fixes[app_id] = {"version": rel["tag_name"], "flaws": ended}
            for i, _, after in pairs:
                i.update(url=after["browser_download_url"], sha256=after["digest"][7:], version=rel["tag_name"])
            if "certified" in app:
                app["certified"]["date"] = now.date().isoformat()
            app["installers"] = [ordered(i, INSTALLER_ORDER) for i in app["installers"]]
            if not args.dry_run:
                path.write_text(json.dumps(ordered(app, APP_ORDER), indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        if why:
            held[app_id] = {"version": why[0], "pinned": oldest(app["installers"]),
                            "name": app["name"], "rule": why[1], "why": why[2]}
            print(f"{app_id}: {why[0]} REFUSED: {why[2]}")
    if not args.dry_run:
        write(HELD, held, known)
        write(PENDING, waiting, known)
        write(FIXES, fixes, known)
        (ROOT / ".moved").write_text(" ".join(moved), encoding="utf-8")
    print(f"{len(moved)} moved, {len(held)} held")


if __name__ == "__main__":
    main()
