"""How full the PC is. Optional work (gesture camera, preloading speech recognition) waits while memory is tight,
because a PC that is out of memory freezes for everything, not just Nova."""

from __future__ import annotations

import time

import psutil

LOW_GB, LOW_PCT = 1.5, 92.0
_seen = (0.0, False)


def free_gb() -> float:
    return psutil.virtual_memory().available / 2**30


def tight() -> bool:
    """Is memory nearly full? Checked at most every 2 s."""
    global _seen
    if time.monotonic() - _seen[0] > 2:
        m = psutil.virtual_memory()
        _seen = (time.monotonic(), m.available / 2**30 < LOW_GB or m.percent >= LOW_PCT)
    return _seen[1]
