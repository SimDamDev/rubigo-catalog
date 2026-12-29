#!/usr/bin/env python3
"""python scripts/test_problems.py: a good known problem passes, each mistake is refused. No network."""
from build_index import problems_checks

GOOD = {"level": "broken", "platform": "windows", "from": "26300.10251", "text": "x", "url": "https://example.org", "date": "2026-12-29"}


def errs(**change):
    entry = {k: v for k, v in {**GOOD, **change}.items() if v is not None}
    return problems_checks({"installers": [{"platform": "windows"}, {"platform": "linux"}], "problems": [entry]})


assert problems_checks({"installers": []}) == problems_checks({"flaws_unchecked": True}) == []
assert all(len(problems_checks({"flaws_unchecked": bad})) == 1 for bad in ("yes", 1, False))
assert errs() == errs(before="28000.1") == errs(platform="linux", **{"from": None}) == []
for word, change in [
    ("level", {"level": "bad"}), ("level", {"level": None}), ("platform", {"platform": "macos", "from": None}),
    ("versions of Windows", {"platform": "linux"}), ("looks like", {"from": "11"}), ("looks like", {"before": "26300"}),
    ("come before", {"before": "26300.9"}), ("text", {"text": ""}), ("text", {"text": "x" * 401}),
    ("https", {"url": "http://example.org"}), ("date", {"date": "soon"}), ("fields", {"severity": "high"}),
]:
    found = errs(**change)
    assert len(found) == 1 and word in found[0], (change, found)
print("ok")
