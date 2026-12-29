"""Rules for every backend test."""

from __future__ import annotations

import threading

import pytest


@pytest.fixture(autouse=True)
def no_timer_outlives_its_test():
    """A timer that a test leaves behind runs during a later one, with that test's folders and settings.

    The console window saves its position 0.25 s after a change. Left pending, that save replaced the
    `config.json` of an unrelated test, but only on a machine where the timing happened to fit.
    """
    before = set(threading.enumerate())
    yield
    pending = [
        t for t in threading.enumerate()
        if isinstance(t, threading.Timer) and t not in before and not t.finished.is_set()
    ]
    for timer in pending:
        timer.cancel()
        timer.join(5)
    names = [getattr(t.function, "__qualname__", repr(t.function)) for t in pending]
    assert not pending, f"the test left a timer running: {names}"
