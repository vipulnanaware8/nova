"""Speed: remember how fast each saved AI answers, and start new conversations on a faster saved one when
the first choice is clearly slow or failing lately. Otherwise the owner's order (Settings › AI keys) wins.

Times are per model call (tool work excluded). A failure counts as a 30 s answer. Samples older than
STALE_S are forgotten, so a skipped AI gets another chance later.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from nova.core import storage

log = logging.getLogger("nova.speed")

SLOW_S = 8.0  # the first choice is only skipped when it typically takes longer than this
FAIL_S = 30.0
STALE_S = 30 * 60
ALPHA = 0.4  # weight of the newest sample
KV = "ai_speed"

_lock = threading.Lock()
_probing: set[str] = set()


def _load() -> dict:
    try:
        return json.loads(storage.get_kv(KV, "{}") or "{}")
    except ValueError:
        return {}


def record(provider: str, seconds: float) -> None:
    with _lock:
        data = _load()
        old = data.get(provider)
        fresh = old and time.time() - old["at"] < STALE_S
        avg = old["avg"] * (1 - ALPHA) + seconds * ALPHA if fresh else seconds
        data[provider] = {"avg": round(avg, 2), "at": time.time()}
        storage.set_kv(KV, json.dumps(data))


def failed(provider: str) -> None:
    record(provider, FAIL_S)


def typical(provider: str) -> float | None:
    entry = _load().get(provider)
    if not entry or time.time() - entry["at"] > STALE_S:
        return None
    return entry["avg"]


def order(chain: list[dict]) -> list[dict]:
    """The chain to use for a new conversation: unchanged unless the first AI is slow (> SLOW_S) and another
    saved one has recently been at least twice as fast."""
    if len(chain) < 2:
        return chain
    first = typical(chain[0]["provider"])
    if first is None or first <= SLOW_S:
        return chain
    timed = [(typical(e["provider"]), e) for e in chain[1:]]
    timed = [(t, e) for t, e in timed if t is not None]
    if not timed:
        return chain
    t, best = min(timed, key=lambda x: x[0])
    if t * 2 > first:
        return chain
    return [best] + [e for e in chain if e is not best]


def needs_probe(chain: list[dict]) -> list[dict]:
    """Saved AIs worth timing now: the first one is slow and these have no recent sample."""
    first = typical(chain[0]["provider"]) if chain else None
    if first is None or first <= SLOW_S:
        return []
    return [e for e in chain[1:] if typical(e["provider"]) is None and e["provider"] not in _probing]


def probe(entry: dict, make_provider) -> None:
    """Time one tiny request on a saved AI (background thread). make_provider(entry) -> Provider."""
    pid = entry["provider"]
    with _lock:
        if pid in _probing:
            return
        _probing.add(pid)
    try:
        p = make_provider(entry)
        p.add_user("Reply with just: OK")
        t0 = time.monotonic()
        p.step("You are a speed test. Reply with just OK.", [], computer=False)
        record(pid, time.monotonic() - t0)
        log.info("speed probe %s: %.1f s", pid, time.monotonic() - t0)
    except Exception as e:
        log.info("speed probe %s failed: %s", pid, e)
        failed(pid)
    finally:
        _probing.discard(pid)
