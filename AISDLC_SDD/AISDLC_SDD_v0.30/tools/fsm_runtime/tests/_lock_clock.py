"""`file_lock` 的假時鐘：等待只撥快、不真等，量到的是「它要求等多久」，與機器忙不忙無關。

WHY：這些測試要證明「不會等第二輪」。用牆鐘量，機器一忙就超過上限（假紅），還每支白等 5 秒。
"""
from __future__ import annotations

import contextlib
import time
from typing import Iterator
from unittest import mock

from tools.fsm_runtime import file_lock as fl_mod


class LockClock:
    def __init__(self) -> None:
        self.started = time.time()
        self.waited = 0.0

    def time(self) -> float:
        return self.started + self.waited

    def sleep(self, seconds: float) -> None:
        self.waited += seconds


@contextlib.contextmanager
def lock_clock() -> Iterator[LockClock]:
    clock = LockClock()
    with mock.patch.object(fl_mod, "time", clock):
        yield clock
