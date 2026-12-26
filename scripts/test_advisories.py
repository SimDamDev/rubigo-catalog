#!/usr/bin/env python3
"""python scripts/test_advisories.py: version ranges as people really write them."""
from advisories import in_range, version

V = version("3.6.1")
assert version("3.6.1rel") == V == version("v3.6.1") and version("4.0.0") == (4,)
assert version("1.2-rc1") is None and version("none") is None
for text, want in {
    "3.6.1rel": True, " 3.6.1": True, "<= 3.5.2": False, "<=3.6.1": True, "< 3.6.1": False,
    "3.7.0.22298": False, "3.5, 3.5.1, 3.5.2": False, ">= 3.0, < 4": True, ">= 3.0, < 3.6": False,
    "0.17-3.7": True, "< 2 || >= 3.6, < 3.7": True, "master": None, "": None,
    "<= pre-release build 24299 (commit ea7d)": None, "3.7 pre-release builds": None,
}.items():
    assert in_range(text, V) is want, (text, in_range(text, V))
print("ok")
