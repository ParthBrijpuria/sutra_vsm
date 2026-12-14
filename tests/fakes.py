"""A fake Executor that replays saved engine streams, so adapter logic is testable offline."""

from __future__ import annotations

import signal
import threading
from pathlib import Path


class FakeProc:
    def __init__(self, lines, *, hang=False, stderr="", dies_on=None, exit_code=0):
        self._lines = list(lines)
        self.hang = hang  # after the lines, block until killed (simulates a stuck agent)
        self._stderr = stderr
        self.dies_on = dies_on or {getattr(signal, "SIGKILL", 9)}
        self.signals: list[int] = []
        self.alive = True
        self.exit_code = exit_code
        self._killed = threading.Event()

    def lines(self):
        yield from self._lines
        if self.hang:
            self._killed.wait()
        else:
            self.alive = False

    def signal(self, sig):
        self.signals.append(sig)
        if sig in self.dies_on:
            self.alive = False
            self._killed.set()

    def wait(self, timeout_s):
        return None if self.alive else self.exit_code

    def is_alive(self):
        return self.alive

    def stderr_tail(self):
        return self._stderr


class FakeExecutor:
    def __init__(self, proc: FakeProc | None = None, raise_on_start: Exception | None = None):
        self.proc = proc
        self.raise_on_start = raise_on_start
        self.calls: list[dict] = []

    def start(self, argv, env, cwd, stdin_text=None):
        self.calls.append({"argv": argv, "env": env, "cwd": cwd, "stdin": stdin_text})
        if self.raise_on_start:
            raise self.raise_on_start
        return self.proc


DOCS = Path(__file__).resolve().parent.parent / "docs"


def sample_lines(name: str) -> list[str]:
    return (DOCS / name).read_text(encoding="utf-8").splitlines()
