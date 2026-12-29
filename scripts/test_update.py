#!/usr/bin/env python3
"""python scripts/test_update.py: each trap is refused, an ordinary release passes. No network."""
import copy
import datetime
import io
import pathlib
import tempfile
import zipfile

import update
from update import Refused

REPO, H = "ann/app", "https://github.com/ann/app/releases/"


def release(tag, sha, date="2026-01-01T00:00:00Z", size=1000, who="ann"):
    return {"tag_name": tag, "draft": False, "prerelease": False, "html_url": f"{H}tag/{tag}", "published_at": date,
            "author": {"login": who}, "assets": [{"name": f"app-{tag}.zip", "size": size, "state": "uploaded",
            "digest": "sha256:" + sha * 64, "updated_at": date, "uploader": {"login": who},
            "browser_download_url": f"{H}download/{tag}/app-{tag}.zip"}]}


INST = [{"platform": "windows", "kind": "download", "format": "archive", "sha256": "a" * 64, "version": "v1.0", "exec": "app.exe",
         "github": {"repo": REPO, "asset": r"^app-.*\.zip$"}}]
OLD, NEW = release("v1.0", "a"), release("v1.1", "b")


def refused(fn, word):
    try:
        fn()
    except Refused as e:
        assert word in str(e), (word, str(e))
    else:
        raise AssertionError(f"not refused: {word}")


def bad(word, change, old=None):
    rel, before = copy.deepcopy(NEW), copy.deepcopy(OLD)
    change(before if old else rel)
    refused(lambda: update.check_release(REPO, {"v1.0": before}, rel, INST), word)


pairs, left = update.check_release(REPO, {"v1.0": OLD}, NEW, INST)
assert len(pairs) == 1 and left is None
bad("moved to another", lambda r: r.update(html_url="https://github.com/eve/app/releases/tag/v1.1"))
bad("not a file of", lambda r: r["assets"][0].update(browser_download_url="https://evil.example/app.zip"))
bad("published by eve", lambda r: r["author"].update(login="eve"))
bad("published by eve", lambda r: r["assets"][0]["uploader"].update(login="eve"))
bad("no file matches", lambda r: r["assets"][0].update(name="other.exe"))
bad("no digest", lambda r: r["assets"][0].update(digest=None))
bad("MB, was", lambda r: r["assets"][0].update(size=100))
bad("MB, was", lambda r: r["assets"][0].update(size=5000))
bad("replaced upstream", lambda r: r["assets"][0].update(digest="sha256:" + "c" * 64), old=True)

# What comes next: newer, stable, newest first.
rels = [release(t, "b") for t in ("v1.0", "v0.9", "v1.2", "v1.10", "v2.0-beta", "v2.0-rc1")]
rels.append({**release("v3.0", "b"), "prerelease": True})
assert [r["tag_name"] for r in update.candidates(rels, OLD, INST)] == ["v1.10", "v1.2"]

# Age: the release or a file put back later.
now = datetime.datetime(2026, 1, 3, tzinfo=datetime.timezone.utc)
assert update.old_enough(NEW, INST, now)
assert not update.old_enough(release("v1.1", "b", "2026-01-02T12:00:00Z"), INST, now)
swapped = copy.deepcopy(NEW)
swapped["assets"][0]["updated_at"] = "2026-01-02T23:00:00Z"
assert not update.old_enough(swapped, INST, now)

# Archives.
update.check_listing(["d/app.exe"], ["d/app.exe", "d/new.dll"], "app.exe")
update.check_listing(["app.exe", "a.bat"], ["app.exe", "b.bat"], "app.exe")
refused(lambda: update.check_listing(["app.exe"], ["app.exe", "run.ps1"], "app.exe"), ".ps1")
refused(lambda: update.check_listing(["app.exe"], ["other.exe"], "app.exe"), "not in the archive")
refused(lambda: update.check_listing(["app.exe"], ["app.exe", "../../x.exe"], "app.exe"), "outside")
refused(lambda: update.check_listing(["app.exe"], ["app.exe", "C:/x.exe"], "app.exe"), "outside")
with tempfile.TemporaryDirectory() as d:
    p = pathlib.Path(d) / "x"
    p.write_bytes(b"not an archive")
    refused(lambda: update.listing(p), "unreadable")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("app.exe", "x")
    assert update.listing(p) == ["app.exe"]
    update.request = lambda url, accept="": io.BytesIO(b"trap")
    refused(lambda: update.download("https://x", "0" * 64, d), "not the one")

# Build attestation, flaws, VirusTotal.
update.attested = lambda repo, sha: sha == "a" * 64
refused(lambda: update.check_content(REPO, NEW, pairs), "attestation")
update.attested = lambda repo, sha: False
update.advisories.from_github = lambda repo, v: [({"id": "CVE-2026-1"}, v, None, False)]
refused(lambda: update.check_content(REPO, NEW, pairs), "CVE-2026-1")
update.advisories.from_github = lambda repo, v: []
update.os.environ["VT_API_KEY"] = "test"
update.virustotal = lambda sha: 9
refused(lambda: update.check_content(REPO, NEW, pairs), "VirusTotal")
del update.os.environ["VT_API_KEY"]

# The whole way: a trapped newest release does not hide the good one before it, and is reported.
trap = release("v1.2", "c", who="eve")
update.latest_tag = lambda repo: "v1.2"
update.api = lambda path: [trap, NEW, OLD]
update.check_content = lambda *a: None
app = {"id": "x", "installers": copy.deepcopy(INST)}
rel, _, why, pending = update.look(app, now)
assert rel["tag_name"] == "v1.1" and why[0] == "v1.2" and why[1] == "people" and "eve" in why[2]
assert pending == {"version": "v1.2", "state": "blocked"}
fresh = release("v1.3", "d", "2026-01-02T12:00:00Z")
update.api = lambda path: [fresh, trap, NEW, OLD]
rel, _, why, pending = update.look(app, now)
assert rel["tag_name"] == "v1.1" and pending == {"version": "v1.3", "state": "waiting", "ready": "2026-01-03T12:00:00Z"}
update.api = lambda path: [trap, NEW]
assert "gone upstream" in update.look(app, now)[2][2]

# One system held back. A second file, for macOS, that eve uploads: Windows goes on, macOS keeps its pin.
def two(tag, sha, mac="ann", win="ann", author="ann", date="2026-01-01T00:00:00Z", mac_size=1000):
    rel = release(tag, sha, date, who=win)
    dmg = {**copy.deepcopy(rel["assets"][0]), "name": f"app-{tag}.dmg", "size": mac_size, "digest": "sha256:" + sha * 64,
           "uploader": {"login": mac}, "browser_download_url": f"{H}download/{tag}/app-{tag}.dmg"}
    return {**rel, "author": {"login": author}, "assets": rel["assets"] + [dmg]}


def systems(win, mac):
    return {"id": "x", "installers": [
        {**copy.deepcopy(INST[0]), "version": win[0], "sha256": win[1] * 64},
        {**copy.deepcopy(INST[0]), "platform": "macos", "format": "installer", "version": mac[0], "sha256": mac[1] * 64,
         "github": {"repo": REPO, "asset": r"^app-.*\.dmg$"}}]}


def run(app, *releases):
    update.latest_tag = lambda repo: releases[0]["tag_name"]
    update.api = lambda path: list(releases)
    rel, pairs, why, pending = update.look(app, now)
    return rel and rel["tag_name"], [i["platform"] for i, _, _ in pairs or []], why, pending


both, first = systems(("v1.0", "a"), ("v1.0", "a")), two("v1.0", "a")
assert run(both, two("v1.1", "b"), first) == ("v1.1", ["windows", "macos"], None, None)
tag, moved, why, pending = run(both, two("v1.1", "b", mac="eve"), first)
assert (tag, moved) == ("v1.1", ["windows"]) and why[:2] == ("v1.1", "people") and why[2].startswith("macos: published by eve")
assert pending == {"version": "v1.1", "state": "blocked"}
tag, moved, why, _ = run(both, two("v1.1", "b", win="eve"), first)
assert (tag, moved) == ("v1.1", ["macos"]) and why[2].startswith("windows: published by eve")
# A stranger who publishes the release itself, or both files: nothing moves.
for trap in (two("v1.1", "b", author="eve"), two("v1.1", "b", mac="eve", win="eve")):
    tag, moved, why, _ = run(both, trap, first)
    assert tag is None and why[1] == "people" and why[2].startswith("macos, windows: published by eve")
# An account known for one system is a stranger for the other.
tag, moved, why, _ = run(both, two("v1.1", "b", win="bob"), two("v1.0", "a", mac="bob"))
assert moved == ["macos"] and why[2].startswith("windows: published by bob")
# Every other rule still stops the release for all the systems.
tag, moved, why, _ = run(both, two("v1.1", "b", mac_size=5000), first)
assert tag is None and why[1] == "size"
# So does a pinned file that was replaced, even the one of a system that would be left out.
tag, moved, why, _ = run(systems(("v1.0", "a"), ("v1.0", "f")), two("v1.1", "b", mac="eve"), first)
assert tag is None and why[1] == "files" and "replaced upstream" in why[2]

# The runs after that one, with Windows on v1.1 and macOS on v1.0. Nothing new: macOS is still reported.
split, second = systems(("v1.1", "b"), ("v1.0", "a")), two("v1.1", "b", mac="eve")
tag, moved, why, pending = run(split, second, first)
assert tag is None and why[:2] == ("v1.1", "people") and why[2].startswith("macos: ") and pending["state"] == "blocked"
# Eve again, and a file that grew since the pin of macOS: Windows goes on.
third = two("v1.2", "c", mac="eve", mac_size=5000)
tag, moved, why, _ = run(split, third, second, first)
assert (tag, moved) == ("v1.2", ["windows"]) and why[0] == "v1.2" and why[2].startswith("macos: ")
# Eve did not publish the Windows file of v1.1: she is still a stranger there.
tag, moved, why, _ = run(split, two("v1.2", "c", mac="eve", win="eve"), second, first)
assert tag is None and why[2].startswith("macos, windows: ")
# The usual account is back: both systems move, and nothing is held any more.
assert run(split, two("v1.2", "c"), second, first) == ("v1.2", ["windows", "macos"], None, None)
assert update.oldest(split["installers"]) == "v1.0"
print("ok")
