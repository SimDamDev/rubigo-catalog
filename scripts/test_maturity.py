#!/usr/bin/env python3
"""Tests of the rules in maturity.py."""
import datetime

from maturity import level

TODAY = datetime.date(2026, 12, 27)
for want, args in [
    ("proven", ("1999", "26.06", TODAY)),
    ("proven", ("2023-12", "v1.0", TODAY)),
    ("proven", ("2010", None, TODAY)),
    ("early", ("2024-01", "v1.0", TODAY)),
    ("early", ("2026-10", "v8.1.5", TODAY)),
    ("early", ("2022-04", "v0.41.1", TODAY)),
    ("sleeping", ("2010", "5.0", TODAY, True, "2026-12-26T00:00:00Z")),
    ("sleeping", ("2010", "5.0", TODAY, False, "2025-12-01T00:00:00Z")),
    ("proven", ("2010", "5.0", TODAY, False, "2026-02-01T00:00:00Z")),
]:
    assert level(*args) == want, (want, args, level(*args))
print("maturity rules OK")
