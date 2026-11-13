"""Progress window shown while an instance is being updated."""

from __future__ import annotations

import functools
import logging
import time
import tkinter as tk
from collections.abc import Callable
from tkinter import messagebox

import customtkinter as ctk

from aem_updater.gui.theme import MUTED_TEXT
from aem_updater.gui.ui_dispatcher import UiDispatcher

logger = logging.getLogger(__name__)

_MAX_LOG_LINES = 2000
_MB = 1024 * 1024


def _if_alive(method):
    """Skip UI updates once the user closed the window (the update keeps running)."""

    @functools.wraps(method)
    def wrapper(self: UpdateWindow, *args, **kwargs):
        try:
            if not self.winfo_exists():
                return None
        except tk.TclError:
            return None
        return method(self, *args, **kwargs)

    return wrapper


class UpdateWindow(ctk.CTkToplevel):
    def __init__(self, master: tk.Misc, instance_name: str, version: str) -> None:
        super().__init__(master)
        self._download_started_at: float | None = None

        self.title(f"Updating {instance_name}")
        self.geometry("780x420")
        self.minsize(640, 340)
        self.transient(master)

        frame = ctk.CTkFrame(self, corner_radius=14)
        frame.pack(fill="both", expand=True, padx=14, pady=14)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(4, weight=1)

        ctk.CTkLabel(
            frame,
            text=f"Updating {instance_name} to AEM {version}",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
        ).grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 6))

        self._stage_label = ctk.CTkLabel(frame, text="Starting...", anchor="w", justify="left")
        self._stage_label.grid(row=1, column=0, sticky="ew", padx=14)

        self._progress_bar = ctk.CTkProgressBar(frame, mode="indeterminate")
        self._progress_bar.grid(row=2, column=0, sticky="ew", padx=14, pady=(8, 2))
        self._progress_bar.start()

        self._progress_detail = ctk.CTkLabel(frame, text="", anchor="w", text_color=MUTED_TEXT)
        self._progress_detail.grid(row=3, column=0, sticky="ew", padx=14)

        self._log = ctk.CTkTextbox(frame, wrap="word")
        self._log.grid(row=4, column=0, sticky="nsew", padx=14, pady=(6, 10))
        self._log.configure(state="disabled")

        ctk.CTkButton(frame, text="Close", width=110, command=self.destroy).grid(
            row=5, column=0, sticky="e", padx=14, pady=(0, 12)
        )
        self.after(100, self.lift)

    @_if_alive
    def set_stage(self, text: str) -> None:
        self._stage_label.configure(text=text)
        self._progress_detail.configure(text="")
        self._set_indeterminate()
        self.append_log("INFO", text)

    @_if_alive
    def append_log(self, level: str, message: str) -> None:
        line = f"{time.strftime('%H:%M:%S')} [{level}] {message}\n"
        self._log.configure(state="normal")
        self._log.insert("end", line)
        excess = int(self._log.index("end-1c").split(".")[0]) - _MAX_LOG_LINES
        if excess > 0:
            self._log.delete("1.0", f"{excess + 1}.0")
        self._log.see("end")
        self._log.configure(state="disabled")

    @_if_alive
    def set_download_progress(self, downloaded: int, total: int) -> None:
        now = time.monotonic()
        if self._download_started_at is None:
            self._download_started_at = now
            self._progress_bar.stop()
            self._progress_bar.configure(mode="determinate")
        elapsed = now - self._download_started_at
        speed = f" - {downloaded / _MB / elapsed:.1f} MB/s" if elapsed > 0 else ""

        if total > 0:
            ratio = min(max(downloaded / total, 0.0), 1.0)
            self._progress_bar.set(ratio)
            text = f"{ratio:.0%} - {downloaded / _MB:.1f} / {total / _MB:.1f} MB{speed}"
        else:
            text = f"{downloaded / _MB:.1f} MB downloaded{speed}"
        self._progress_detail.configure(text=text)

    @_if_alive
    def finish(self, success: bool, message: str) -> None:
        self._progress_bar.stop()
        self._progress_bar.configure(mode="determinate")
        self._progress_bar.set(1.0 if success else 0.0)
        self._stage_label.configure(text="Update completed." if success else "Update not completed.")
        self._progress_detail.configure(text="")
        self.append_log("INFO" if success else "ERROR", message)
        self.lift()

    def _set_indeterminate(self) -> None:
        self._download_started_at = None
        self._progress_bar.configure(mode="indeterminate")
        self._progress_bar.start()


class GuiUpdateListener:
    """``UpdateListener`` implementation that forwards events to the UI thread."""

    def __init__(
        self,
        dispatcher: UiDispatcher,
        window: UpdateWindow,
        on_stage: Callable[[str], None],
    ) -> None:
        self._dispatcher = dispatcher
        self._window = window
        self._on_stage = on_stage

    def on_stage(self, message: str) -> None:
        logger.info(message)
        self._dispatcher.post(self._window.set_stage, message)
        self._dispatcher.post(self._on_stage, message)

    def on_event(self, level: str, message: str) -> None:
        self._dispatcher.post(self._window.append_log, level, message)

    def on_download_progress(self, downloaded: int, total: int) -> None:
        self._dispatcher.post(self._window.set_download_progress, downloaded, total)

    def confirm(self, title: str, message: str) -> bool:
        return bool(self._dispatcher.call(self._ask, title, message))

    def _ask(self, title: str, message: str) -> bool:
        parent = self._window if self._window.winfo_exists() else self._window.master
        return messagebox.askyesno(title, message, parent=parent)


def describe_error(exc: BaseException) -> str:
    """One-line, user-facing description of an exception."""
    message = str(exc).strip()
    if not message:
        return type(exc).__name__
    return message.splitlines()[0]
