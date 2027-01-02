#!/usr/bin/env python3
"""python scripts/test_remote.py: the release that people receive is the one that is checked. No network."""
import json

import build_index

SHA = "a" * 64
ANSWERS = {  # one repository, several products: the latest release is the one of another product
    "latest": {"assets": [{"name": "web-2.zip"}]},
    "tags/desktop-v1": {"assets": [{"name": "App 1.exe", "digest": f"sha256:{SHA}"}]},
    "tags/old": {"assets": [{"name": "App 1.exe", "digest": None}]},
}


def http_ok(url):
    found = ANSWERS.get(url.removeprefix("https://api.github.com/repos/o/r/releases/"))
    return found is not None, json.dumps(found or {}).encode()


build_index.http_ok = http_ok


def errs(asset=r"^App .*\.exe$", **change):
    inst = {"kind": "download", "github": {"repo": "o/r", "asset": asset}, "sha256": SHA, "version": "desktop-v1",
            "url": "https://github.com/o/r/releases/download/desktop-v1/App%201.exe", **change}
    return build_index.remote_checks({"installers": [{k: v for k, v in inst.items() if v is not None}]})


assert errs() == [], errs()
assert errs(version="old") == [], errs(version="old")  # an old release has no digest
for word, change in [
    ("not in the release", {"url": "https://github.com/o/r/releases/download/desktop-v1/gone.exe"}),
    ("another file", {"sha256": "b" * 64}),
    ("no release desktop-v9", {"version": "desktop-v9"}),
    ("does not match", {"asset": r"\.dmg$"}),
    # Not pinned: people receive the latest release.
    ("matches", {"url": None, "version": None, "sha256": None}),
]:
    found = errs(**change)
    assert len(found) == 1 and word in found[0], (change, found)
assert errs(asset=r"^web-", url=None, version=None, sha256=None) == []
print("ok")
