#!/usr/bin/env python3
"""python scripts/test_turns.py: GitHub answers 60 calls an hour, the apps are read in turns. No network."""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import urllib.error

import advisories
import maturity

CALLS = 2
FLAW = {"id": "CVE-1", "versions": ["1"]}


def run(root, calls, today, broken=()):
    """One scheduled run that may call GitHub `calls` times. Returns the apps read and the last line."""
    asked = []

    def collect(app):
        if app["id"] in broken:
            raise urllib.error.URLError("no answer")
        if len(asked) == calls:
            raise advisories.OutOfCalls
        asked.append(app["id"])
        return [FLAW] if app["id"] == "a.b" else []

    advisories.ROOT, advisories.OUT, advisories.READ = root, root / "advisories.json", root / "flaws_read.json"
    advisories.collect, advisories.today, sys.argv = collect, lambda: today, ["advisories.py"]
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            advisories.main()
        except SystemExit as e:
            assert not e.code, out.getvalue()
    return asked, out.getvalue().strip().splitlines()[-1]


with tempfile.TemporaryDirectory() as d:
    root = pathlib.Path(d)
    (root / "apps").mkdir()
    for i in ("a.b", "a.c", "a.d", "a.e", "a.f"):
        (root / "apps" / f"{i}.json").write_text(json.dumps({"id": i}))
    (root / "advisories.json").write_text(json.dumps({"a.f": [FLAW]}))
    flaws = lambda: set(json.loads((root / "advisories.json").read_text()))

    asked, last = run(root, CALLS, "2027-01-02")
    assert asked == ["a.b", "a.c"] and "3 not read" in last, (asked, last)
    assert flaws() == {"a.b", "a.f"}, "an app that waits keeps its flaws"
    asked, last = run(root, CALLS, "2027-01-02")
    assert asked == ["a.d", "a.e"] and "1 not read" in last, (asked, last)
    asked, last = run(root, CALLS, "2027-01-02")
    assert asked == ["a.f"] and "0 not read" in last, (asked, last)
    assert flaws() == {"a.b"}
    assert run(root, CALLS, "2027-01-02")[0] == [], "all read today"
    # The next day starts with the apps read first; one that cannot be read does not stop the others.
    asked, last = run(root, 9, "2027-01-03", broken={"a.c"})
    assert asked == ["a.b", "a.d", "a.e", "a.f"] and "1 not read" in last, (asked, last)
    assert run(root, 1, "2027-01-04")[0] == ["a.c"], "the one that waits since the longest time is first"


# Out of calls, or only a repository that refuses?
def refuse(code, left):
    def urlopen(*_, **__):
        raise urllib.error.HTTPError("u", code, "no", {"X-RateLimit-Remaining": left}, None)
    return urlopen


for code, left, want in [(403, "0", advisories.OutOfCalls), (429, "5", advisories.OutOfCalls),
                         (403, "5", urllib.error.HTTPError), (404, "5", urllib.error.HTTPError)]:
    advisories.urllib.request.urlopen = refuse(code, left)
    try:
        advisories.get("https://api.github.com/repos/o/r")
    except want:
        continue
    raise AssertionError((code, left))


# Many repositories in one call; one that changed its name is read on its own.
urls = []


def get(url):
    urls.append(url)
    if "/search/" in url:
        return {"items": [{"full_name": "O/One", "created_at": "2020-01-01T00:00:00Z"}]}
    return {"full_name": "new/name", "created_at": "2021-01-01T00:00:00Z"}


advisories.get = get
found = maturity.repositories(["o/one", "old/name"])
assert found["o/one"]["created_at"][:4] == "2020" and found["old/name"]["created_at"][:4] == "2021"
assert len(urls) == 2 and "repo%3Ao%2Fone" in urls[0] and urls[1].endswith("/repos/old/name"), urls
print("ok")
