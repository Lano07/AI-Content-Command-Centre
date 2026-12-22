"""Keep a Windows laptop awake while a job runs.

A laptop that falls asleep stops the job in the middle. Windows lets a program ask for the
computer to stay on while it works: the screen may still turn off, and closing the lid still
puts the laptop to sleep. The request ends with the job, or with the worker.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from contextlib import contextmanager

#: Flags of ``SetThreadExecutionState``: "until I say otherwise", "the computer is needed".
_CONTINUOUS, _SYSTEM_REQUIRED = 0x80000000, 0x00000001


@contextmanager
def keep_awake() -> Iterator[None]:
    if sys.platform != "win32":
        yield
        return
    import ctypes

    def ask(flags: int) -> None:
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint32(flags))

    ask(_CONTINUOUS | _SYSTEM_REQUIRED)
    try:
        yield
    finally:
        ask(_CONTINUOUS)
