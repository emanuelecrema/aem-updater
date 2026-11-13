"""Thread-safe bridge from worker threads to the Tk main loop.

Tk widgets must only be touched from the main thread. Workers enqueue
callables; the main loop drains the queue periodically.
"""

from __future__ import annotations

import functools
import logging
import queue
import threading
import tkinter as tk
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

_MAX_TASKS_PER_TICK = 200


class UiClosedError(RuntimeError):
    """The window was closed while a worker was waiting for the UI."""


class UiDispatcher:
    def __init__(self, root: tk.Misc, poll_interval_ms: int = 50) -> None:
        self._root = root
        self._poll_interval_ms = poll_interval_ms
        self._queue: queue.SimpleQueue[Callable[[], Any]] = queue.SimpleQueue()
        self._closed = threading.Event()
        self._main_thread = threading.current_thread()

    def start(self) -> None:
        self._root.after(self._poll_interval_ms, self._drain)

    def close(self) -> None:
        self._closed.set()

    def post(self, callback: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        """Run ``callback`` on the UI thread (fire and forget)."""
        if not self._closed.is_set():
            self._queue.put(functools.partial(callback, *args, **kwargs))

    def call(self, callback: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Run ``callback`` on the UI thread and wait for its result."""
        if threading.current_thread() is self._main_thread:
            return callback(*args, **kwargs)

        done = threading.Event()
        outcome: dict[str, Any] = {}

        def runner() -> None:
            try:
                outcome["value"] = callback(*args, **kwargs)
            except BaseException as exc:  # re-raised in the worker thread
                outcome["error"] = exc
            finally:
                done.set()

        self.post(runner)
        while not done.wait(0.2):
            if self._closed.is_set():
                raise UiClosedError("The application window was closed")
        if "error" in outcome:
            raise outcome["error"]
        return outcome.get("value")

    def _drain(self) -> None:
        if self._closed.is_set():
            return
        try:
            for _ in range(_MAX_TASKS_PER_TICK):
                try:
                    task = self._queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    task()
                except Exception:
                    logger.exception("UI callback failed")
        finally:
            if not self._closed.is_set():
                self._root.after(self._poll_interval_ms, self._drain)
