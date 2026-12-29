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


INST = [{"kind": "download", "format": "archive", "sha256": "a" * 64, "version": "v1.0", "exec": "app.exe",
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
    refused(lambda: update.check_release(REPO, before, rel, INST), word)


assert len(update.check_release(REPO, OLD, NEW, INST)) == 1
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
pairs = update.check_release(REPO, OLD, NEW, INST)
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
print("ok")
