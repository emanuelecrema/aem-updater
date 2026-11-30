"""Main window: list of configured instances, version check and update actions."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import customtkinter as ctk

from aem_updater import APP_TITLE, __version__
from aem_updater.context import AppContext
from aem_updater.core.instance import AemInstance
from aem_updater.core.version import AemVersion
from aem_updater.gui.add_instance_dialog import AddInstanceDialog
from aem_updater.gui.theme import MUTED_TEXT, TREEVIEW_STYLE, setup_appearance, style_treeview
from aem_updater.gui.ui_dispatcher import UiClosedError, UiDispatcher
from aem_updater.gui.update_window import GuiUpdateListener, UpdateWindow, describe_error
from aem_updater.services.local_instance_service import InstanceInfo
from aem_updater.services.update_workflow import UpdateResult

logger = logging.getLogger(__name__)

# (column id, heading, width, anchor)
_COLUMNS = (
    ("name", "Name", 180, "w"),
    ("path", "Path", 420, "w"),
    ("version", "Local Version", 160, "center"),
    ("status", "Status", 120, "center"),
    ("updated", "Up to date", 120, "center"),
)


class MainWindow(ctk.CTk):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self._ctx = ctx
        self._dispatcher = UiDispatcher(self)
        self._infos_by_item: dict[str, InstanceInfo] = {}
        self._detail_labels: dict[str, ctk.CTkLabel] = {}
        self._is_checking = False
        self._is_updating = False

        self.title(f"{APP_TITLE} {__version__}")
        self.geometry("1180x680")
        self.minsize(900, 560)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.protocol("WM_DELETE_WINDOW", self._exit_application)

        style_treeview()
        self._build_menu()
        self._build_header()
        self._build_body()

        self._dispatcher.start()
        self._show_latest_version(self._ctx.state_repository.get_latest_verified())
        self._reload_instances()
        self.after(200, self._check_latest_version)

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Add instance...", accelerator="Ctrl+N", command=self._open_add_dialog)
        file_menu.add_command(label="Remove selected instance", command=self._remove_selected_instance)
        file_menu.add_separator()
        file_menu.add_command(label="Open data folder", command=self._open_data_folder)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", accelerator="Ctrl+Q", command=self._exit_application)
        menubar.add_cascade(label="File", menu=file_menu)
        self.configure(menu=menubar)

        self.bind_all("<Control-n>", lambda _event: self._open_add_dialog())
        self.bind_all("<Control-q>", lambda _event: self._exit_application())

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, corner_radius=18)
        header.grid(row=0, column=0, sticky="nsew", padx=18, pady=(18, 10))
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(header, text="AEM Instances", font=ctk.CTkFont(size=28, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=18, pady=(18, 6)
        )
        ctk.CTkLabel(
            header,
            text=f"Instances file: {self._ctx.instances_repository.file_path}",
            font=ctk.CTkFont(size=13),
            text_color=MUTED_TEXT,
        ).grid(row=1, column=0, sticky="w", padx=18, pady=(0, 14))

        self._latest_label = ctk.CTkLabel(header, text="", font=ctk.CTkFont(size=13, weight="bold"))
        self._latest_label.grid(row=2, column=0, sticky="w", padx=18, pady=(0, 16))

        actions = ctk.CTkFrame(header, fg_color="transparent")
        actions.grid(row=0, column=1, rowspan=3, sticky="e", padx=18, pady=18)

        self._summary_label = ctk.CTkLabel(actions, text="", font=ctk.CTkFont(size=13, weight="bold"))
        self._summary_label.grid(row=0, column=0, padx=(0, 12))

        ctk.CTkButton(actions, text="Refresh", command=self._reload_instances, width=120).grid(row=0, column=1)
        self._check_button = ctk.CTkButton(actions, text="Check AEM", command=self._check_latest_version, width=120)
        self._check_button.grid(row=1, column=1, pady=(10, 0))

    def _build_body(self) -> None:
        container = ctk.CTkFrame(self, corner_radius=18)
        container.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 10))
        container.grid_columnconfigure(0, weight=3)
        container.grid_columnconfigure(1, weight=2)
        container.grid_rowconfigure(0, weight=1)
        self._build_table(container)
        self._build_details(container)

    def _build_table(self, container: ctk.CTkFrame) -> None:
        table_frame = ctk.CTkFrame(container, corner_radius=16)
        table_frame.grid(row=0, column=0, sticky="nsew", padx=(14, 8), pady=14)
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)

        self._tree = ttk.Treeview(
            table_frame,
            columns=[column[0] for column in _COLUMNS],
            show="headings",
            style=TREEVIEW_STYLE,
            selectmode="browse",
        )
        for column_id, heading, width, anchor in _COLUMNS:
            self._tree.heading(column_id, text=heading)
            self._tree.column(column_id, width=width, anchor=anchor, stretch=False)
        self._tree.grid(row=0, column=0, sticky="nsew")
        self._tree.bind("<<TreeviewSelect>>", lambda _event: self._on_selection())

        y_scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self._tree.yview)
        y_scrollbar.grid(row=0, column=1, sticky="ns")
        x_scrollbar = ttk.Scrollbar(table_frame, orient="horizontal", command=self._tree.xview)
        x_scrollbar.grid(row=1, column=0, sticky="ew")
        self._tree.configure(yscrollcommand=y_scrollbar.set, xscrollcommand=x_scrollbar.set)

    def _build_details(self, container: ctk.CTkFrame) -> None:
        # Scrollable content on top, action button pinned below it so it stays
        # visible whatever the window height.
        panel = ctk.CTkFrame(container, corner_radius=16)
        panel.grid(row=0, column=1, sticky="nsew", padx=(8, 14), pady=14)
        panel.grid_columnconfigure(0, weight=1)
        panel.grid_rowconfigure(0, weight=1)

        details = ctk.CTkScrollableFrame(panel, corner_radius=0, fg_color="transparent")
        details.grid(row=0, column=0, sticky="nsew", padx=4, pady=(4, 0))
        details.grid_columnconfigure(0, weight=1)
        self._details_frame = details

        ctk.CTkLabel(details, text="Details", font=ctk.CTkFont(size=20, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=18, pady=(18, 10)
        )
        row = 1
        for _column_id, heading, _width, _anchor in _COLUMNS:
            ctk.CTkLabel(details, text=heading, font=ctk.CTkFont(size=12, weight="bold"), text_color=MUTED_TEXT).grid(
                row=row, column=0, sticky="w", padx=18, pady=(0, 4)
            )
            value = ctk.CTkLabel(
                details, text="-", justify="left", anchor="w", wraplength=340, font=ctk.CTkFont(size=14)
            )
            value.grid(row=row + 1, column=0, sticky="ew", padx=18, pady=(0, 12))
            self._detail_labels[_column_id] = value
            row += 2

        self._hint = ctk.CTkTextbox(
            details, wrap="word", height=96, fg_color=("#f8fafc", "#1f2937"), text_color=MUTED_TEXT
        )
        self._hint.grid(row=row, column=0, sticky="ew", padx=18, pady=(16, 12))
        self._set_hint("Select a row to inspect the configured instance.")

        self._update_button = ctk.CTkButton(panel, text="Update instance", command=self._start_update, state="disabled")
        self._update_button.grid(row=1, column=0, sticky="w", padx=22, pady=(10, 18))
        # add="+": CTkScrollableFrame uses its own <Configure> binding to update the
        # scroll region; replacing it leaves the bottom of the content unreachable.
        details.bind("<Configure>", self._on_details_resize, add="+")

    # ------------------------------------------------------------------
    # Instances table
    # ------------------------------------------------------------------

    def _reload_instances(self, select_path: str | None = None) -> None:
        if select_path is None:
            selected = self._selected_info()
            select_path = selected.instance.path if selected else None

        self._tree.delete(*self._tree.get_children())
        self._infos_by_item.clear()

        try:
            instances = self._ctx.instances_repository.load()
        except (OSError, ValueError) as exc:
            logger.error("Cannot load instances: %s", exc)
            self._summary_label.configure(text="Load failed")
            self._set_hint(f"Cannot read {self._ctx.instances_repository.file_path}:\n{exc}")
            self._on_selection()
            return

        latest = self._ctx.state_repository.get_latest_verified()
        for instance in instances:
            info = self._ctx.local_instance_service.inspect(instance, latest)
            item_id = self._tree.insert("", tk.END, values=self._row_values(info))
            self._infos_by_item[item_id] = info

        detected = sum(1 for info in self._infos_by_item.values() if info.detected)
        self._summary_label.configure(text=f"{len(instances)} configured, {detected} with version")
        if not instances:
            self._set_hint("No instances configured. Use File > Add instance.")
        self._select_item(self._find_item(select_path) if select_path else None)

    @staticmethod
    def _row_values(info: InstanceInfo) -> tuple[str, ...]:
        return (
            info.instance.display_name,
            str(Path(info.instance.path).expanduser()),
            info.version_text or "unknown",
            "Detected" if info.detected else "Missing",
            info.update_status.value,
        )

    def _find_item(self, path: str) -> str | None:
        for item_id, info in self._infos_by_item.items():
            if info.instance.points_to(path):
                return item_id
        return None

    def _select_item(self, item_id: str | None) -> None:
        children = self._tree.get_children()
        if item_id is None and children:
            item_id = children[0]
        if item_id is not None:
            self._tree.selection_set(item_id)
            self._tree.focus(item_id)
            self._tree.see(item_id)
        self._on_selection()

    def _selected_info(self) -> InstanceInfo | None:
        selection = self._tree.selection()
        return self._infos_by_item.get(selection[0]) if selection else None

    def _on_selection(self) -> None:
        info = self._selected_info()
        values = self._row_values(info) if info else ("-",) * len(_COLUMNS)
        for (column_id, *_rest), value in zip(_COLUMNS, values, strict=True):
            self._detail_labels[column_id].configure(text=value)
        self._refresh_buttons()

    def _refresh_buttons(self) -> None:
        busy = self._is_checking or self._is_updating
        info = self._selected_info()
        can_update = info is not None and info.can_update and not busy
        self._update_button.configure(
            state="normal" if can_update else "disabled",
            text="Updating..." if self._is_updating else "Update instance",
        )
        self._check_button.configure(
            state="disabled" if busy else "normal",
            text="Checking..." if self._is_checking else "Check AEM",
        )

    def _on_details_resize(self, _event: tk.Event) -> None:
        wrap_length = max(self._details_frame.winfo_width() - 54, 180)
        for label in self._detail_labels.values():
            label.configure(wraplength=wrap_length)

    def _set_hint(self, text: str) -> None:
        self._hint.configure(state="normal")
        self._hint.delete("1.0", "end")
        self._hint.insert("1.0", text)
        self._hint.configure(state="disabled")

    # ------------------------------------------------------------------
    # Instances management
    # ------------------------------------------------------------------

    def _open_add_dialog(self) -> None:
        AddInstanceDialog(self, on_add=self._add_instance)

    def _add_instance(self, instance: AemInstance) -> None:
        try:
            added = self._ctx.instances_repository.add(instance)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Save failed", f"Could not save instance:\n{exc}", parent=self)
            return
        if not added:
            messagebox.showinfo(
                "Already configured", "An instance with the same path is already configured.", parent=self
            )
            return
        self._reload_instances(select_path=instance.path)
        self._set_hint("Instance added successfully.")

    def _remove_selected_instance(self) -> None:
        info = self._selected_info()
        if info is None:
            return
        if self._is_updating:
            messagebox.showinfo("Update running", "Wait for the running update to finish.", parent=self)
            return
        question = f"Remove {info.instance.display_name} from the list?\n\nNo files are deleted from disk."
        if not messagebox.askyesno("Remove instance", question, parent=self):
            return
        try:
            self._ctx.instances_repository.remove(info.instance)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Save failed", f"Could not remove instance:\n{exc}", parent=self)
            return
        self._reload_instances()

    def _open_data_folder(self) -> None:
        folder = self._ctx.config.data_dir
        folder.mkdir(parents=True, exist_ok=True)
        try:
            if os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
            else:
                opener = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([opener, str(folder)])
        except OSError as exc:
            messagebox.showinfo("Data folder", f"{folder}\n\n(Could not open it: {exc})", parent=self)

    # ------------------------------------------------------------------
    # Latest version check
    # ------------------------------------------------------------------

    def _show_latest_version(self, version: AemVersion | None, note: str = "") -> None:
        text = f"Latest verified AEM: {version or 'unknown'}"
        self._latest_label.configure(text=f"{text} ({note})" if note else text)

    def _check_latest_version(self) -> None:
        if self._is_checking or self._is_updating:
            return
        self._is_checking = True
        self._refresh_buttons()
        self._show_latest_version(self._ctx.state_repository.get_latest_verified(), "checking...")
        threading.Thread(target=self._check_worker, name="check-latest-aem", daemon=True).start()

    def _check_worker(self) -> None:
        try:
            latest = self._ctx.version_checker.check()
        except Exception as exc:
            logger.exception("Latest version check failed")
            self._dispatcher.post(self._on_check_done, None, exc)
        else:
            self._dispatcher.post(self._on_check_done, latest, None)

    def _on_check_done(self, latest: AemVersion | None, error: Exception | None) -> None:
        self._is_checking = False
        if error is not None:
            stored = self._ctx.state_repository.get_latest_verified()
            self._show_latest_version(stored, f"check failed: {describe_error(error)}")
        else:
            self._show_latest_version(latest)
        self._reload_instances()

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def _start_update(self) -> None:
        info = self._selected_info()
        if self._is_updating or self._is_checking or info is None or not info.can_update:
            return
        latest = self._ctx.state_repository.get_latest_verified()
        if latest is None:
            self._set_hint("Run 'Check AEM' first to verify the latest version.")
            return

        instance = info.instance
        self._is_updating = True
        self._refresh_buttons()
        self._set_hint(f"Updating {instance.display_name} to {latest}...")

        window = UpdateWindow(self, instance.display_name, str(latest))
        listener = GuiUpdateListener(self._dispatcher, window, on_stage=self._set_hint)
        threading.Thread(
            target=self._update_worker,
            args=(instance, latest, listener, window),
            name="update-instance",
            daemon=True,
        ).start()

    def _update_worker(
        self,
        instance: AemInstance,
        latest: AemVersion,
        listener: GuiUpdateListener,
        window: UpdateWindow,
    ) -> None:
        try:
            result = self._ctx.update_workflow.run(instance, latest, listener)
        except UiClosedError:
            logger.warning("Window closed during the update of %s", instance.display_name)
            return
        except Exception as exc:
            logger.exception("Update of %s failed", instance.display_name)
            listener.on_event("ERROR", str(exc))
            result = UpdateResult(False, f"Update failed: {describe_error(exc)}")
        self._dispatcher.post(self._on_update_done, instance, window, result)

    def _on_update_done(self, instance: AemInstance, window: UpdateWindow, result: UpdateResult) -> None:
        self._is_updating = False
        window.finish(result.success, result.message)
        self._reload_instances(select_path=instance.path)
        self._set_hint(result.message)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _exit_application(self) -> None:
        if self._is_updating:
            question = "An update is running. Exiting now may leave a half-prepared instance.\n\nExit anyway?"
            if not messagebox.askyesno("Exit", question, parent=self):
                return
        self._dispatcher.close()
        self.destroy()

    def report_callback_exception(self, exc_type, exc_value, exc_traceback) -> None:
        """Errors raised in Tk callbacks: log them instead of printing to a missing console."""
        logger.error("Unexpected UI error", exc_info=(exc_type, exc_value, exc_traceback))
        messagebox.showerror(APP_TITLE, f"Unexpected error: {describe_error(exc_value)}", parent=self)


def run_gui(ctx: AppContext) -> int:
    setup_appearance()
    MainWindow(ctx).mainloop()
    return 0
