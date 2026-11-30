"""Dialog to register a new AEM instance (quickstart jar or instance folder)."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from aem_updater.core.instance import AemInstance
from aem_updater.gui.theme import SECONDARY_BUTTON

# How often to check that the main window has not been raised above the dialog.
_WATCH_INTERVAL_MS = 200


class AddInstanceDialog(ctk.CTkToplevel):
    def __init__(self, master: tk.Misc, on_add: Callable[[AemInstance], None]) -> None:
        super().__init__(master)
        self._on_add = on_add
        self._owner = master.winfo_toplevel()
        self._native_dialog_open = False
        self._watch_job: str | None = None
        self._name_var = tk.StringVar()
        self._path_var = tk.StringVar()

        self.title("Add AEM Instance")
        self.geometry("700x250")
        self.resizable(False, False)
        self.transient(self._owner)
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Return>", lambda _event: self._submit())
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<FocusOut>", self._on_focus_out, add="+")
        # CTkToplevel finishes its own setup asynchronously: on Windows it hides and
        # shows the window again to color the title bar. Grab the focus only after that.
        self.after(250, self._activate)

    def destroy(self) -> None:
        if self._watch_job is not None:
            self.after_cancel(self._watch_job)
            self._watch_job = None
        super().destroy()

    def _build(self) -> None:
        frame = ctk.CTkFrame(self, corner_radius=14)
        frame.pack(fill="both", expand=True, padx=14, pady=14)
        frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Add a new instance", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, columnspan=4, sticky="w", padx=14, pady=(14, 10)
        )

        ctk.CTkLabel(frame, text="Name (optional)").grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))
        self._name_entry = ctk.CTkEntry(
            frame, textvariable=self._name_var, placeholder_text="Example: local-author", width=420
        )
        self._name_entry.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(0, 14), pady=(0, 6))

        ctk.CTkLabel(frame, text="Path").grid(row=2, column=0, sticky="w", padx=14, pady=(0, 6))
        ctk.CTkEntry(
            frame,
            textvariable=self._path_var,
            placeholder_text="Select a quickstart .jar or an instance folder",
        ).grid(row=2, column=1, columnspan=3, sticky="ew", padx=(0, 14), pady=(0, 6))

        ctk.CTkButton(frame, text="Browse JAR", command=self._browse_jar, width=110).grid(
            row=3, column=1, sticky="w", padx=(0, 8), pady=(6, 0)
        )
        ctk.CTkButton(frame, text="Browse folder", command=self._browse_folder, width=120).grid(
            row=3, column=2, sticky="w", pady=(6, 0)
        )

        ctk.CTkButton(frame, text="Add", command=self._submit, width=90).grid(
            row=4, column=2, sticky="e", pady=(18, 14)
        )
        ctk.CTkButton(frame, text="Cancel", command=self.destroy, width=90, **SECONDARY_BUTTON).grid(
            row=4, column=3, sticky="e", padx=(8, 14), pady=(18, 14)
        )

    def _activate(self, attempts_left: int = 20) -> None:
        # Poll instead of wait_visibility(): that runs a nested event loop and
        # can resume after the dialog has already been closed.
        try:
            if not self.winfo_exists():
                return
            if not self.winfo_viewable() and attempts_left > 0:
                self.after(100, self._activate, attempts_left - 1)
                return
            # Re-apply: the hide/show done by CTkToplevel on Windows can drop it.
            self.transient(self._owner)
            self._bring_to_front()
            self._name_entry.focus_set()
            self._keep_above_owner()
        except tk.TclError:
            pass  # closed meanwhile

    def _keep_above_owner(self) -> None:
        """Bring this dialog back if the main window was raised above it.

        Clicking the main window makes the window manager raise it, and while
        this dialog holds a grab Tk delivers no event to the main window, so
        the real stacking order is checked instead (works on Windows and X11).
        """
        self._watch_job = None
        if self._raise_if_covered():
            self._watch_job = self.after(_WATCH_INTERVAL_MS, self._keep_above_owner)

    def _on_focus_out(self, _event: tk.Event) -> None:
        # React right away instead of waiting for the next periodic check.
        self.after(50, self._raise_if_covered)

    def _raise_if_covered(self) -> bool:
        """Lift this dialog if it is below the main window; False once it is closed."""
        try:
            if not self.winfo_exists():
                return False
            if not self._native_dialog_open and self.winfo_viewable():
                below = self.tk.call("wm", "stackorder", self._w, "isbelow", self._owner._w)
                if self.tk.getboolean(below):
                    self._bring_to_front()
            return True
        except tk.TclError:
            return False  # closed meanwhile

    def _browse_jar(self) -> None:
        selected = self._run_native_dialog(
            filedialog.askopenfilename,
            title="Select AEM quickstart JAR",
            filetypes=[("JAR files", "*.jar"), ("All files", "*.*")],
        )
        if selected:
            self._path_var.set(selected)

    def _browse_folder(self) -> None:
        selected = self._run_native_dialog(filedialog.askdirectory, title="Select AEM instance folder")
        if selected:
            self._path_var.set(selected)

    def _run_native_dialog(self, dialog: Callable[..., str], **options) -> str:
        """Open a native (file/message) dialog without losing this window.

        While this dialog holds a grab, a native dialog may open behind it, and
        when it closes the focus can go back to the main window, sending this
        dialog to the background. Release the grab while the native dialog is
        open, then bring this window back to the front.
        """
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self._native_dialog_open = True
        try:
            return dialog(parent=self, **options)
        finally:
            self._native_dialog_open = False
            if self.winfo_exists():
                self._bring_to_front()

    def _bring_to_front(self) -> None:
        try:
            if not self.winfo_exists():
                return
            self.lift()
            self.focus_force()
            self.grab_set()
        except tk.TclError:
            pass  # destroyed meanwhile, or not viewable yet (the grab is retried on next activation)

    def _submit(self) -> None:
        raw_path = self._path_var.get().strip()
        if not raw_path:
            self._run_native_dialog(
                messagebox.showerror, title="Missing path", message="Please select an instance path."
            )
            return

        candidate = Path(raw_path).expanduser()
        if not candidate.exists():
            self._run_native_dialog(
                messagebox.showerror, title="Path not found", message=f"The path does not exist:\n{candidate}"
            )
            return
        if not (candidate.is_file() or candidate.is_dir()):
            self._run_native_dialog(messagebox.showerror, title="Invalid path", message="Select a file or a directory.")
            return

        instance = AemInstance(path=str(candidate.resolve()), name=self._name_var.get().strip() or None)
        self.destroy()
        self._on_add(instance)
