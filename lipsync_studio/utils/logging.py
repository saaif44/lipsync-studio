"""Tiny structured console logger (no external deps)."""
from __future__ import annotations

import sys
import time

_LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}
_COLORS = {"DEBUG": "\033[90m", "INFO": "\033[36m", "WARN": "\033[33m", "ERROR": "\033[31m"}
_RESET = "\033[0m"


class Logger:
    def __init__(self, level: str = "INFO", color: bool = True):
        self.level = _LEVELS.get(level.upper(), 20)
        self.color = color and sys.stdout.isatty()
        self._sinks = []  # extra consumers, e.g. the web UI log buffer

    def subscribe(self, fn) -> None:
        """Register a callback that receives (level, plain_message)."""
        self._sinks.append(fn)

    def unsubscribe(self, fn) -> None:
        if fn in self._sinks:
            self._sinks.remove(fn)

    def _emit(self, level: str, msg: str) -> None:
        if _LEVELS[level] < self.level:
            return
        ts = time.strftime("%H:%M:%S")
        tag = f"{_COLORS[level]}{level:<5}{_RESET}" if self.color else f"{level:<5}"
        print(f"[{ts}] {tag} {msg}", flush=True)
        for fn in list(self._sinks):
            try:
                fn(level, msg)
            except Exception:  # noqa: BLE001 - never let a sink break logging
                pass

    def debug(self, m: str) -> None: self._emit("DEBUG", m)
    def info(self, m: str) -> None: self._emit("INFO", m)
    def warn(self, m: str) -> None: self._emit("WARN", m)
    def error(self, m: str) -> None: self._emit("ERROR", m)

    def step(self, n: int, total: int, m: str) -> None:
        self.info(f"[{n}/{total}] {m}")


log = Logger()
