#!/usr/bin/env python3
"""Write rubigo.json: the release of Rubigo that the installed copies update to.

    release.py v0.2.0

Run it by hand once the release is published and tried, then open a PR. No robot runs it: the
catalog signature covers the program that every user will start.
"""
import json
import pathlib
import re
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = "SimDamDev/rubigo"
SETUPS = {"windows-x86_64": ("windows", "x86_64"), "windows-arm64": ("windows", "aarch64")}


def main():
    tag = sys.argv[1]
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        sys.exit("usage: release.py vX.Y.Z")
    with urllib.request.urlopen(f"https://api.github.com/repos/{REPO}/releases/tags/{tag}", timeout=30) as r:
        rel = json.load(r)
    if rel["draft"] or rel["prerelease"]:
        sys.exit(f"{tag} is a draft or a pre-release")
    version, files = tag[1:], []
    assets = {a["name"]: a for a in rel["assets"]}
    for label, (platform, arch) in SETUPS.items():
        a = assets[f"rubigo-{version}-{label}-setup.exe"]
        files.append({"platform": platform, "arch": arch, "url": a["browser_download_url"],
                      "sha256": a["digest"].removeprefix("sha256:")})
    out = {"version": version, "page": rel["html_url"], "files": files}
    (ROOT / "rubigo.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"rubigo.json: {version}, {len(files)} files")


if __name__ == "__main__":
    main()
