#!/usr/bin/env python3
"""Collect the published security flaws of the versions this catalog installs, into advisories.json.

Sources: the security advisories of the app's GitHub repository, and the NVD for the apps listed in
NVD below (by CPE). A flaw is kept only when its affected range can be read and holds a version on
offer: the pinned release, or what Flathub, Homebrew and winget install today. The others are listed
as "unclear" on stderr, for a human to look at. What a flaw is and how it works stays on the advisory page: people
need to know what to do, not how to use it. An empty list does not mean an app is safe.

GitHub answers 60 calls an hour without a token, fewer than there are apps. So the apps take turns:
flaws_read.json says when each one was last read, and a run reads those that were not read today, the
longest ago first, until GitHub stops answering. The next run goes on from there.

Usage:
  scripts/advisories.py               # every app not read today
  scripts/advisories.py <id> [<id>…]  # only these apps, even if they were read today

Set GITHUB_TOKEN to avoid API rate limits. An app that cannot be read keeps its previous flaws.
"""
import argparse
import datetime
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "advisories.json"
READ = ROOT / "flaws_read.json"
SEVERITIES = ["critical", "high", "medium", "low"]
KEEP = 20
# app id -> CPE vendor:product
NVD = {
    "com.rustdesk.RustDesk": "rustdesk:rustdesk",
    "org.blender.Blender": "blender:blender",
    "org.gimp.GIMP": "gimp:gimp",
    "org.inkscape.Inkscape": "inkscape:inkscape",
    "org.kde.krita": "kde:krita",
    "org.libreoffice.LibreOffice": "libreoffice:libreoffice",
    "org.videolan.VLC": "videolan:vlc_media_player",
    "org.mozilla.thunderbird": "mozilla:thunderbird",
    "org.7-zip.7-Zip": "7-zip:7-zip",
    "org.bunkus.mkvtoolnix-gui": "mkvtoolnix:mkvtoolnix",
    "fr.handbrake.ghb": "handbrake:handbrake",
    "org.keepassxc.KeePassXC": "keepassxc:keepassxc",
    "org.audacityteam.Audacity": "audacityteam:audacity",
    "org.mozilla.firefox": "mozilla:firefox",
    "org.qbittorrent.qBittorrent": "qbittorrent:qbittorrent",
    "org.wireshark.Wireshark": "wireshark:wireshark",
    "net.winscp.WinSCP": "winscp:winscp",
    "uk.org.greenend.chiark.sgtatham.putty": "putty:putty",
    "com.wireguard.windows": "wireguard:wireguard",
    "org.telegram.desktop": "telegram:telegram_desktop",
}
_cache = {}


class OutOfCalls(Exception):
    """GitHub answers no more: stop here, the next run goes on."""


def today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def get(url):
    if url not in _cache:
        headers = {"User-Agent": "rubigo-catalog"}
        if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
        for wait in (30, 60, 0):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
                    _cache[url] = json.load(r)
                break
            except urllib.error.HTTPError as e:
                if url.startswith("https://api.github.com/") and (
                        e.code == 429 or e.code == 403 and e.headers.get("X-RateLimit-Remaining") == "0"):
                    raise OutOfCalls from e
                if e.code not in (429, 503) or not wait:
                    raise
                time.sleep(wait)
    return _cache[url]


def version(text):
    """'desktop-v2026.11.2' -> (2026, 11, 2); None when there is no number or it is a pre-release."""
    m = re.search(r"\d+(?:\.\d+)*", text or "")
    if not m or re.match(r"[-._]?(a|b|rc|alpha|beta|dev|pre)[-._]?\d*\b", text[m.end():], re.I):
        return None
    nums = [int(n) for n in m[0].split(".")]
    while len(nums) > 1 and nums[-1] == 0:
        nums.pop()
    return tuple(nums)


NUMBER = r"v?\d+(?:\.\d+)*(?:rel)?"
TERM = re.compile(rf"(<=|>=|<|>|=)?\s*({NUMBER})(?:\s*-\s*({NUMBER}))?", re.I)


def in_range(text, v):
    """Is v in this hand-written range? True, False, or None when it cannot be read for sure."""
    text = (text or "").strip()
    if not text or re.sub(r"\s*(,|\|\||and|versions?)\s*", "", TERM.sub("", text), flags=re.I).strip():
        return None
    results = []
    for group in text.split("||"):
        bounds, exact = [], []
        for op, a, b in TERM.findall(group):
            a, b = version(a), version(b) if b else None
            if b:
                exact.append(a <= v <= b)
            elif op in ("", "="):
                exact.append(v == a)
            else:
                bounds.append({"<=": v <= a, ">=": v >= a, "<": v < a, ">": v > a}[op])
        if bounds and exact:
            return None
        results.append(all(bounds) if bounds else any(exact))
    return any(results)


def offered(app):
    """{version text} of what the catalog installs today."""
    found = set()
    # winget last: GitHub answers 60 requests an hour without a token, enough for the advisories only.
    for inst in sorted(app["installers"], key=lambda i: i["kind"] == "winget"):
        kind = inst["kind"]
        if kind == "download":
            if inst.get("version"):
                found.add(inst["version"])
        elif kind == "flatpak" and inst.get("remote", "flathub") == "flathub":
            rel = get(f"https://flathub.org/api/v2/appstream/{inst['ref']}").get("releases") or []
            stable = [r["version"] for r in rel if r.get("type", "stable") == "stable" and version(r["version"])]
            found.update(stable[:1])
        elif kind == "homebrew" and inst["package"].count("/") == 0:
            what = "cask" if inst.get("cask", True) else "formula"
            meta = get(f"https://formulae.brew.sh/api/{what}/{inst['package']}.json")
            found.add(meta["version"].split(",")[0] if what == "cask" else meta["versions"]["stable"])
        elif kind == "winget" and re.fullmatch(r"9[0-9A-Z]{11}", inst["package"]):
            continue  # Microsoft Store: it gives no version number
        elif kind == "winget" and (not found or os.environ.get("GITHUB_TOKEN")):
            pkg = inst["package"]
            path = "/".join([pkg[0].lower(), *pkg.split(".")])
            names = [e["name"] for e in get(f"https://api.github.com/repos/microsoft/winget-pkgs/contents/manifests/{path}")
                     if e["type"] == "dir" and re.match(r"v?\d", e["name"]) and version(e["name"])]
            if names:
                found.add(max(names, key=version))
    # "3.2.8.0" and "3.2.8" are the same version: keep the short one
    return set({version(v): v for v in sorted(found, key=len, reverse=True) if version(v)}.values())


def github_repo(app):
    for inst in app["installers"]:
        if "github" in inst:
            return inst["github"]["repo"]
    m = re.match(r"https://github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$", app["source_code"])
    return m[1] if m else None


def from_github(repo, versions):
    for adv in get(f"https://api.github.com/repos/{repo}/security-advisories?state=published&per_page=100"):
        if adv.get("withdrawn_at"):
            continue
        hit, fixed, unclear = set(), None, False
        for vuln in adv.get("vulnerabilities") or []:
            patched = version(vuln.get("patched_versions"))
            for v in versions:
                if patched and version(v) >= patched:
                    continue
                r = in_range(vuln.get("vulnerable_version_range"), version(v))
                if r:
                    hit.add(v)
                    fixed = vuln["patched_versions"].strip() if patched else fixed
                unclear |= r is None
        flaw = {"id": adv.get("cve_id") or adv["ghsa_id"], "severity": adv.get("severity") or "medium",
                "date": adv["published_at"][:10], "url": adv["html_url"]}
        yield flaw, hit, fixed, unclear and not hit


def from_nvd(cpe, versions):
    start = 0
    while True:
        time.sleep(7)  # 5 requests per 30 seconds without a key
        page = get("https://services.nvd.nist.gov/rest/json/cves/2.0?noRejected&" + urllib.parse.urlencode(
            {"virtualMatchString": f"cpe:2.3:a:{cpe}", "startIndex": start}))
        for item in page["vulnerabilities"]:
            cve = item["cve"]
            hit, fixed, unclear = set(), None, False
            for m in (m for c in cve.get("configurations", []) for n in c["nodes"] for m in n["cpeMatch"]):
                parts = m["criteria"].split(":")
                if not m["vulnerable"] or ":".join(parts[3:5]) != cpe:
                    continue
                limits = {k: version(m[k]) for k in ("versionStartIncluding", "versionStartExcluding",
                                                     "versionEndIncluding", "versionEndExcluding") if m.get(k)}
                for v in versions:
                    n = version(v)
                    if limits and None not in limits.values():
                        ok = (n >= limits.get("versionStartIncluding", n) and n <= limits.get("versionEndIncluding", n)
                              and ("versionStartExcluding" not in limits or n > limits["versionStartExcluding"])
                              and ("versionEndExcluding" not in limits or n < limits["versionEndExcluding"]))
                    else:
                        ok = not limits and parts[6] in ("*", "-", "") and version(parts[5]) == n
                    if ok and limits and not any(k.startswith("versionEnd") for k in limits):
                        unclear = True  # "since 3.0.2", often with the fix named only in the text
                    elif ok:
                        hit.add(v)
                        fixed = m.get("versionEndExcluding") or fixed
            scores = [d.get("cvssData", {}).get("baseSeverity") or d.get("baseSeverity")
                      for metric in cve.get("metrics", {}).values() for d in metric]
            severity = next((s.lower() for s in scores if s and s.lower() in SEVERITIES), "medium")
            yield ({"id": cve["id"], "severity": severity, "date": cve["published"][:10],
                    "url": f"https://nvd.nist.gov/vuln/detail/{cve['id']}"}, hit, fixed, unclear and not hit)
        start += page["resultsPerPage"]
        if start >= page["totalResults"] or not page["resultsPerPage"]:
            return


def collect(app):
    versions = offered(app)
    repo, cpe, found = github_repo(app), NVD.get(app["id"]), {}
    if not versions:
        print(f"{app['id']}: no version found, not checked", file=sys.stderr)
        return []
    for flaw, hit, fixed, unclear in [*(from_github(repo, versions) if repo else []),
                                      *(from_nvd(cpe, versions) if cpe else [])]:
        if unclear:
            print(f"{app['id']}: unclear range, {flaw['severity']} {flaw['id']}: {flaw['url']}", file=sys.stderr)
        if hit and flaw["id"] not in found:
            found[flaw["id"]] = {**flaw, "versions": sorted(hit, key=version)}
            if fixed:
                found[flaw["id"]]["fixed"] = fixed
    newest = sorted(found.values(), key=lambda f: f["date"], reverse=True)
    if not repo and not cpe:
        print(f"{app['id']}: no source to check", file=sys.stderr)
    return sorted(newest, key=lambda f: SEVERITIES.index(f["severity"]))[:KEEP]


def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="app ids (default: all those not read today)")
    args = ap.parse_args()
    apps = {app["id"]: app for app in map(load, sorted((ROOT / "apps").glob("*.json")))}
    flaws = {i: f for i, f in load(OUT).items() if i in apps}
    read = {i: day for i, day in load(READ).items() if i in apps}
    due = [i for i in apps if (i in args.ids if args.ids else read.get(i) != today())]
    failed = 0
    for i in sorted(due, key=lambda i: read.get(i, "")):
        try:
            found = collect(apps[i])
        except OutOfCalls:
            print("GitHub answers no more calls for now: the other apps wait for the next run", file=sys.stderr)
            break
        except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as e:
            print(f"{i}: {e!r}, previous flaws kept", file=sys.stderr)
            failed += 1
            continue
        print(f"{i}: {len(found)} flaw(s)")
        read[i] = today()
        flaws.pop(i, None)
        if found:
            flaws[i] = found
    for path, what in (OUT, flaws), (READ, read):
        what = {i: what[i] for i in apps if i in what}
        path.write_text(json.dumps(what, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    waiting = sum(read.get(i) != today() for i in apps)
    print(f"{len(flaws)} apps with known flaws, {waiting} not read today, {today()}")
    sys.exit(1 if failed == len(apps) else 0)


if __name__ == "__main__":
    main()
