from pathlib import Path
import os
import shutil
import subprocess
import sys
import tkinter as tk
import threading
import time
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from models.instance import AemInstance
from storage.instances_config_repository import InstancesConfigRepository


class InstancesDashboard(ctk.CTk):
    def __init__(self, ctx, instances_file: str | None = None) -> None:
        super().__init__()
        self._ctx = ctx
        self._instances_file = instances_file or ctx.config.instances_file_path
        self._instances_repo = InstancesConfigRepository(self._instances_file)
        self._rows_by_id: dict[str, dict[str, str]] = {}
        self._instances_by_id: dict[str, AemInstance] = {}
        self._download_popup: ctk.CTkToplevel | None = None
        self._download_progress_label: ctk.CTkLabel | None = None
        self._download_speed_label: ctk.CTkLabel | None = None
        self._download_progress_bar: ctk.CTkProgressBar | None = None
        self._download_started_at: float | None = None
        self._update_popup: ctk.CTkToplevel | None = None
        self._update_popup_status_label: ctk.CTkLabel | None = None
        self._update_popup_textbox: ctk.CTkTextbox | None = None
        self._chromium_install_popup: ctk.CTkToplevel | None = None
        self._chromium_install_status_label: ctk.CTkLabel | None = None
        self._chromium_install_textbox: ctk.CTkTextbox | None = None
        self._chromium_install_progress_bar: ctk.CTkProgressBar | None = None
        self._chromium_install_close_button: ctk.CTkButton | None = None
        self._chromium_install_last_output: list[str] = []
        self._detail_value_labels: list[ctk.CTkLabel] = []
        self._is_checking_aem = False
        self._is_updating_instance = False

        self.title("AEM Updater")
        self.geometry("1180x680")
        self.minsize(900, 560)

        ctk.set_appearance_mode("system")
        ctk.set_default_color_theme("green")

        self._build_menu()
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_table()
        self._build_details()
        self._load_latest_verified_version()
        self._load_instances()
        self.after(200, self._check_latest_verified_version)

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)
        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Add instance", command=self._open_add_instance_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self._exit_application)
        menubar.add_cascade(label="File", menu=file_menu)
        self.configure(menu=menubar)

        self.bind_all("<Control-n>", lambda _event: self._open_add_instance_dialog())
        self.bind_all("<Control-q>", lambda _event: self._exit_application())

    def _exit_application(self) -> None:
        if self._is_updating_instance:
            should_exit = messagebox.askyesno(
                title="Exit",
                message=(
                    "An update is currently running. "
                    "Are you sure you want to exit the application?"
                ),
                parent=self,
            )
            if not should_exit:
                return
        self.destroy()

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, corner_radius=18)
        header.grid(row=0, column=0, sticky="nsew", padx=18, pady=(18, 10))
        header.grid_columnconfigure(0, weight=1)

        title = ctk.CTkLabel(
            header,
            text="AEM Instances",
            font=ctk.CTkFont(size=28, weight="bold"),
        )
        title.grid(row=0, column=0, sticky="w", padx=18, pady=(18, 6))

        self._subtitle_label = ctk.CTkLabel(
            header,
            text=f"Source: {Path(self._instances_file).expanduser()}",
            font=ctk.CTkFont(size=13),
            text_color=("#4b5563", "#cbd5e1"),
        )
        self._subtitle_label.grid(row=1, column=0, sticky="w", padx=18, pady=(0, 14))

        self._latest_verified_label = ctk.CTkLabel(
            header,
            text="Latest verified AEM: unknown",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=("#1f2937", "#e2e8f0"),
        )
        self._latest_verified_label.grid(row=2, column=0, sticky="w", padx=18, pady=(0, 16))

        actions = ctk.CTkFrame(header, fg_color="transparent")
        actions.grid(row=0, column=1, rowspan=3, sticky="e", padx=18, pady=18)

        self._summary_label = ctk.CTkLabel(
            actions,
            text="",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self._summary_label.grid(row=0, column=0, padx=(0, 12))

        refresh_button = ctk.CTkButton(
            actions,
            text="Refresh",
            command=self._load_instances,
            width=120,
        )
        refresh_button.grid(row=0, column=1)

        self._verify_aem_button = ctk.CTkButton(
            actions,
            text="Check AEM",
            command=self._check_latest_verified_version,
            width=120,
        )
        self._verify_aem_button.grid(row=1, column=1, pady=(10, 0))

    def _build_table(self) -> None:
        container = ctk.CTkFrame(self, corner_radius=18)
        container.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 10))
        container.grid_columnconfigure(0, weight=3)
        container.grid_columnconfigure(1, weight=2)
        container.grid_rowconfigure(0, weight=1)

        table_frame = ctk.CTkFrame(container, corner_radius=16)
        table_frame.grid(row=0, column=0, sticky="nsew", padx=(14, 8), pady=14)
        table_frame.grid_columnconfigure(0, weight=1)
        table_frame.grid_rowconfigure(0, weight=1)
        table_frame.grid_rowconfigure(1, weight=0)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Aem.Treeview",
            rowheight=34,
            font=("Segoe UI", 10),
            background="#f8fafc",
            fieldbackground="#f8fafc",
            foreground="#111827",
            borderwidth=0,
        )
        style.configure(
            "Aem.Treeview.Heading",
            font=("Segoe UI", 10, "bold"),
            background="#dbeafe",
            foreground="#0f172a",
            relief="flat",
        )
        style.map(
            "Aem.Treeview",
            background=[("selected", "#bfdbfe")],
            foreground=[("selected", "#0f172a")],
        )

        columns = ("name", "path", "version", "status", "updated")
        self._tree = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            style="Aem.Treeview",
        )
        self._tree.heading("name", text="Name")
        self._tree.heading("path", text="Path")
        self._tree.heading("version", text="Local Version")
        self._tree.heading("status", text="Status")
        self._tree.heading("updated", text="Up to date")
        self._tree.column("name", width=180, anchor="w", stretch=False)
        self._tree.column("path", width=420, anchor="w", stretch=False)
        self._tree.column("version", width=160, anchor="center", stretch=False)
        self._tree.column("status", width=120, anchor="center", stretch=False)
        self._tree.column("updated", width=120, anchor="center", stretch=False)
        self._tree.grid(row=0, column=0, sticky="nsew")
        self._tree.bind("<<TreeviewSelect>>", self._handle_selection)

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self._tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self._tree.configure(yscrollcommand=scrollbar.set)

        x_scrollbar = ttk.Scrollbar(table_frame, orient="horizontal", command=self._tree.xview)
        x_scrollbar.grid(row=1, column=0, sticky="ew")
        self._tree.configure(xscrollcommand=x_scrollbar.set)

        self._details_frame = ctk.CTkScrollableFrame(container, corner_radius=16)
        self._details_frame.grid(row=0, column=1, sticky="nsew", padx=(8, 14), pady=14)
        self._details_frame.grid_columnconfigure(0, weight=1)

    def _build_details(self) -> None:
        title = ctk.CTkLabel(
            self._details_frame,
            text="Details",
            font=ctk.CTkFont(size=20, weight="bold"),
        )
        title.grid(row=0, column=0, sticky="w", padx=18, pady=(18, 10))

        self._detail_name = self._build_detail_value(row=1, label="Name")
        self._detail_path = self._build_detail_value(row=2, label="Path")
        self._detail_version = self._build_detail_value(row=3, label="Local Version")
        self._detail_status = self._build_detail_value(row=4, label="Status")
        self._detail_hint = ctk.CTkTextbox(
            self._details_frame,
            wrap="word",
            height=96,
            fg_color=("#f8fafc", "#1f2937"),
            text_color=("#4b5563", "#cbd5e1"),
        )
        self._detail_hint.grid(row=5, column=0, sticky="nsew", padx=18, pady=(16, 18))
        self._set_detail_hint_text("Select a row to inspect the configured instance.")
        self._details_frame.bind("<Configure>", self._handle_details_resize)

        self._update_instance_button = ctk.CTkButton(
            self._details_frame,
            text="Update instance",
            command=self._update_selected_instance,
            state="disabled",
        )
        self._update_instance_button.grid(row=6, column=0, sticky="w", padx=18, pady=(0, 18))

    def _build_detail_value(self, row: int, label: str) -> ctk.CTkLabel:
        section_label = ctk.CTkLabel(
            self._details_frame,
            text=label,
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=("#475569", "#cbd5e1"),
        )
        section_label.grid(row=row * 2 - 1, column=0, sticky="w", padx=18, pady=(0, 4))

        value_label = ctk.CTkLabel(
            self._details_frame,
            text="-",
            justify="left",
            anchor="w",
            wraplength=340,
            font=ctk.CTkFont(size=14),
        )
        value_label.grid(row=row * 2, column=0, sticky="ew", padx=18, pady=(0, 12))
        self._detail_value_labels.append(value_label)
        return value_label

    def _handle_details_resize(self, _event) -> None:
        # Keep text wrapping responsive so long values stay readable in the details panel.
        wrap_length = max(self._details_frame.winfo_width() - 54, 180)
        for label in self._detail_value_labels:
            label.configure(wraplength=wrap_length)

    def _set_detail_hint_text(self, text: str) -> None:
        self._detail_hint.configure(state="normal")
        self._detail_hint.delete("1.0", "end")
        self._detail_hint.insert("1.0", text)
        self._detail_hint.configure(state="disabled")

    def _dispatch_to_ui(self, callback, *args, **kwargs) -> None:
        if threading.current_thread() is threading.main_thread():
            callback(*args, **kwargs)
            return
        self.after(0, lambda: callback(*args, **kwargs))

    def _call_on_ui_thread(self, callback, *args, **kwargs):
        if threading.current_thread() is threading.main_thread():
            return callback(*args, **kwargs)

        completed = threading.Event()
        result: dict[str, object] = {}

        def runner() -> None:
            try:
                result["value"] = callback(*args, **kwargs)
            except Exception as exc:  # pragma: no cover - defensive UI bridge
                result["error"] = exc
            finally:
                completed.set()

        self.after(0, runner)
        completed.wait()
        error = result.get("error")
        if isinstance(error, Exception):
            raise error
        return result.get("value")

    def _load_latest_verified_version(self) -> None:
        latest_verified = self._ctx.state_repository.load_version(
            key="latest_verified_aem_version"
        )
        if latest_verified:
            self._latest_verified_label.configure(
                text=f"Latest verified AEM: {latest_verified}"
            )
            return
        self._latest_verified_label.configure(text="Latest verified AEM: unknown")

    def _check_latest_verified_version(self) -> None:
        if self._is_checking_aem:
            return

        self._is_checking_aem = True
        self._verify_aem_button.configure(state="disabled", text="Checking...")
        self._latest_verified_label.configure(text="Latest verified AEM: checking...")
        self.update_idletasks()

        thread = threading.Thread(
            target=self._check_latest_verified_version_worker,
            name="check-latest-aem",
            daemon=True,
        )
        thread.start()

    def _check_latest_verified_version_worker(self) -> None:
        previous_latest_verified = self._ctx.state_repository.load_version(
            key="latest_verified_aem_version"
        )

        try:
            latest_feature = self._ctx.release_service.get_latest_release()
            if latest_feature is None:
                self._dispatch_to_ui(
                    self._latest_verified_label.configure,
                    text="Latest verified AEM: feature release not found",
                )
                return

            latest_feature_train = self._ctx.local_instance_service.extract_feature_train(
                latest_feature.version
            )
            if latest_feature_train is None:
                self._dispatch_to_ui(
                    self._latest_verified_label.configure,
                    text=(
                        "Latest verified AEM: could not parse feature "
                        f"release ({latest_feature.version})"
                    ),
                )
                return

            latest_maintenance = self._ctx.release_service.get_latest_maintenance_release()
            if latest_maintenance is None:
                self._dispatch_to_ui(
                    self._latest_verified_label.configure,
                    text="Latest verified AEM: maintenance release not found",
                )
                return

            latest_number = self._ctx.local_instance_service.extract_maintenance_number(
                latest_maintenance.version
            )
            if latest_number is None:
                self._dispatch_to_ui(
                    self._latest_verified_label.configure,
                    text=(
                        "Latest verified AEM: could not parse maintenance "
                        f"release ({latest_maintenance.version})"
                    ),
                )
                return

            latest_verified = f"{latest_feature_train}.{latest_number}"
            if (
                previous_latest_verified
                and previous_latest_verified != latest_verified
            ):
                self._ctx.updater_service.clear_sdk_cache()
                self._ctx.state_repository.delete_key("cached_aem_sdk_version")
            self._ctx.state_repository.save_version(
                latest_verified,
                key="latest_verified_aem_version",
            )
            self._dispatch_to_ui(
                self._latest_verified_label.configure,
                text=f"Latest verified AEM: {latest_verified}",
            )
            self._dispatch_to_ui(self._load_instances)
        except Exception as exc:
            self._dispatch_to_ui(
                self._latest_verified_label.configure,
                text=f"Latest verified AEM: check failed ({exc})",
            )
        finally:
            self._dispatch_to_ui(self._finish_check_latest_verified_version)

    def _finish_check_latest_verified_version(self) -> None:
        self._is_checking_aem = False
        self._verify_aem_button.configure(state="normal", text="Check AEM")

    def _load_instances(self) -> None:
        self._rows_by_id.clear()
        self._instances_by_id.clear()
        for item_id in self._tree.get_children():
            self._tree.delete(item_id)

        latest_verified = self._ctx.state_repository.load_version(
            key="latest_verified_aem_version"
        )

        try:
            instances = self._instances_repo.load()
        except Exception as exc:
            self._summary_label.configure(text="Load failed")
            self._set_detail_values(
                name="-",
                path="-",
                version="-",
                status=f"Error: {exc}",
                updated="Unknown",
            )
            return

        configured_count = len(instances)
        detected_versions = 0

        for instance in instances:
            resolved_path = str(Path(instance.path).expanduser())
            display_name = instance.name or instance.instance_dir().name or instance.path
            version = self._ctx.local_instance_service.get_version(instance)
            status = "Detected" if version else "Missing"
            updated = self._resolve_update_status(version, latest_verified)
            if version:
                detected_versions += 1

            item_id = self._tree.insert(
                "",
                tk.END,
                values=(display_name, resolved_path, version or "unknown", status, updated),
            )
            self._rows_by_id[item_id] = {
                "name": display_name,
                "path": resolved_path,
                "version": version or "unknown",
                "status": status,
                "updated": updated,
            }
            self._instances_by_id[item_id] = instance

        self._summary_label.configure(
            text=f"{configured_count} configured, {detected_versions} with version"
        )

        if self._tree.get_children():
            first_item = self._tree.get_children()[0]
            self._tree.selection_set(first_item)
            self._tree.focus(first_item)
            self._handle_selection(None)
        else:
            self._set_detail_values(
                name="-",
                path="-",
                version="-",
                status="No instances configured",
                updated="Unknown",
            )
            self._update_instance_button.configure(state="disabled")

    def _open_add_instance_dialog(self) -> None:
        dialog = ctk.CTkToplevel(self)
        dialog.title("Add AEM Instance")
        dialog.geometry("700x250")
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.lift()

        frame = ctk.CTkFrame(dialog, corner_radius=14)
        frame.pack(fill="both", expand=True, padx=14, pady=14)
        frame.grid_columnconfigure(1, weight=1)

        title = ctk.CTkLabel(
            frame,
            text="Add a new instance",
            font=ctk.CTkFont(size=18, weight="bold"),
        )
        title.grid(row=0, column=0, columnspan=4, sticky="w", padx=14, pady=(14, 10))

        name_var = tk.StringVar()
        path_var = tk.StringVar()

        name_label = ctk.CTkLabel(frame, text="Name (optional)")
        name_label.grid(row=1, column=0, sticky="w", padx=14, pady=(0, 6))

        name_entry = ctk.CTkEntry(
            frame,
            textvariable=name_var,
            placeholder_text="Example: local-author",
            width=420,
        )
        name_entry.grid(row=1, column=1, columnspan=3, sticky="ew", padx=(0, 14), pady=(0, 6))

        path_label = ctk.CTkLabel(frame, text="Path")
        path_label.grid(row=2, column=0, sticky="w", padx=14, pady=(0, 6))

        path_entry = ctk.CTkEntry(
            frame,
            textvariable=path_var,
            placeholder_text="Select a quickstart .jar or an instance folder",
        )
        path_entry.grid(row=2, column=1, columnspan=3, sticky="ew", padx=(0, 14), pady=(0, 6))

        def browse_jar() -> None:
            selected = filedialog.askopenfilename(
                parent=dialog,
                title="Select AEM quickstart JAR",
                filetypes=[("JAR files", "*.jar"), ("All files", "*.*")],
            )
            if selected:
                path_var.set(selected)

        def browse_folder() -> None:
            selected = filedialog.askdirectory(
                parent=dialog,
                title="Select AEM instance folder",
            )
            if selected:
                path_var.set(selected)

        browse_jar_button = ctk.CTkButton(
            frame,
            text="Browse JAR",
            command=browse_jar,
            width=110,
        )
        browse_jar_button.grid(row=3, column=1, sticky="w", padx=(0, 8), pady=(6, 0))

        browse_folder_button = ctk.CTkButton(
            frame,
            text="Browse folder",
            command=browse_folder,
            width=120,
        )
        browse_folder_button.grid(row=3, column=2, sticky="w", pady=(6, 0))

        def save_instance() -> None:
            raw_path = path_var.get().strip()
            if not raw_path:
                messagebox.showerror(
                    title="Missing path",
                    message="Please select an instance path.",
                    parent=dialog,
                )
                return

            candidate = Path(raw_path).expanduser()
            if not candidate.exists():
                messagebox.showerror(
                    title="Path not found",
                    message=f"The path does not exist:\n{candidate}",
                    parent=dialog,
                )
                return

            if not candidate.is_file() and not candidate.is_dir():
                messagebox.showerror(
                    title="Invalid path",
                    message="Select a file or a directory.",
                    parent=dialog,
                )
                return

            instance_name = name_var.get().strip() or None
            instance = AemInstance(path=str(candidate.resolve()), name=instance_name)

            try:
                added = self._instances_repo.add_instance(instance)
            except Exception as exc:
                messagebox.showerror(
                    title="Save failed",
                    message=f"Could not save instance:\n{exc}",
                    parent=dialog,
                )
                return

            dialog.destroy()
            if not added:
                messagebox.showinfo(
                    title="Already configured",
                    message="An instance with the same path is already configured.",
                    parent=self,
                )
                return

            self._load_instances()
            self._select_instance_by_path(str(candidate.resolve()))
            self._set_detail_hint_text("Instance added successfully.")

        save_button = ctk.CTkButton(frame, text="Add", command=save_instance, width=90)
        save_button.grid(row=4, column=2, sticky="e", pady=(18, 14))

        cancel_button = ctk.CTkButton(
            frame,
            text="Cancel",
            command=dialog.destroy,
            width=90,
            fg_color=("#cbd5e1", "#334155"),
            text_color=("#0f172a", "#f8fafc"),
        )
        cancel_button.grid(row=4, column=3, sticky="e", padx=(8, 14), pady=(18, 14))
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        self.after(100, lambda: self._activate_modal_dialog(dialog, name_entry))

    def _activate_modal_dialog(self, dialog: ctk.CTkToplevel, focus_widget: tk.Widget) -> None:
        if not dialog.winfo_exists():
            return

        dialog.update_idletasks()
        try:
            dialog.wait_visibility()
        except tk.TclError:
            pass  # On Windows, CTkToplevel may briefly hide/show during init; continue anyway

        try:
            dialog.grab_set()
        except tk.TclError:
            pass  # grab_set may fail if window is not yet fully mapped; non-fatal

        dialog.focus_force()
        focus_widget.focus_set()

    def _select_instance_by_path(self, selected_path: str) -> None:
        target = str(Path(selected_path).expanduser().resolve())
        for item_id, row in self._rows_by_id.items():
            row_path = str(Path(row.get("path", "")).expanduser().resolve())
            if row_path != target:
                continue
            self._tree.selection_set(item_id)
            self._tree.focus(item_id)
            self._tree.see(item_id)
            self._handle_selection(None)
            return

    def _handle_selection(self, _event) -> None:
        selected = self._tree.selection()
        if not selected:
            self._update_instance_button.configure(state="disabled")
            return
        row = self._rows_by_id.get(selected[0])
        if row is None:
            self._update_instance_button.configure(state="disabled")
            return
        self._set_detail_values(**row)
        can_update = row.get("updated") == "No"
        self._update_instance_button.configure(state="normal" if can_update else "disabled")

    def _set_detail_values(
        self,
        *,
        name: str,
        path: str,
        version: str,
        status: str,
        updated: str,
    ) -> None:
        self._detail_name.configure(text=name)
        self._detail_path.configure(text=path)
        self._detail_version.configure(text=version)
        self._detail_status.configure(text=status)

    def _show_download_popup(self, instance_name: str) -> None:
        self._close_download_popup()

        popup = ctk.CTkToplevel(self)
        popup.title("Downloading AEM SDK")
        popup.geometry("520x170")
        popup.resizable(False, False)
        popup.transient(self)
        popup.lift()

        frame = ctk.CTkFrame(popup, corner_radius=14)
        frame.pack(fill="both", expand=True, padx=14, pady=14)

        title = ctk.CTkLabel(
            frame,
            text=f"Downloading SDK for {instance_name}",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
            justify="left",
            wraplength=470,
        )
        title.pack(fill="x", padx=14, pady=(14, 8))

        progress_label = ctk.CTkLabel(
            frame,
            text="Starting download...",
            anchor="w",
            justify="left",
        )
        progress_label.pack(fill="x", padx=14)

        speed_label = ctk.CTkLabel(
            frame,
            text="Speed: calculating...",
            anchor="w",
            justify="left",
            text_color=("#475569", "#cbd5e1"),
        )
        speed_label.pack(fill="x", padx=14, pady=(2, 0))

        progress_bar = ctk.CTkProgressBar(frame)
        progress_bar.pack(fill="x", padx=14, pady=(10, 12))
        progress_bar.set(0)

        self._download_popup = popup
        self._download_progress_label = progress_label
        self._download_speed_label = speed_label
        self._download_progress_bar = progress_bar
        self._download_started_at = time.monotonic()
        self.update_idletasks()

    def _update_download_popup_progress(self, downloaded: int, total: int) -> None:
        if self._download_popup is None:
            return
        if not self._download_popup.winfo_exists():
            self._download_popup = None
            self._download_progress_label = None
            self._download_progress_bar = None
            return

        downloaded_mb = downloaded / (1024 * 1024)
        elapsed = 0.0
        if self._download_started_at is not None:
            elapsed = max(time.monotonic() - self._download_started_at, 0.0)
        speed_mbps = (downloaded_mb / elapsed) if elapsed > 0 else 0.0

        if self._download_speed_label is not None:
            self._download_speed_label.configure(text=f"Speed: {speed_mbps:.2f} MB/s")

        if total > 0:
            ratio = min(max(downloaded / total, 0.0), 1.0)
            total_mb = total / (1024 * 1024)
            if self._download_progress_bar is not None:
                self._download_progress_bar.set(ratio)
            if self._download_progress_label is not None:
                self._download_progress_label.configure(
                    text=f"{int(ratio * 100)}% - {downloaded_mb:.1f}/{total_mb:.1f} MB"
                )
        else:
            if self._download_progress_label is not None:
                self._download_progress_label.configure(
                    text=f"Downloaded {downloaded_mb:.1f} MB"
                )

        self.update_idletasks()

    def _close_download_popup(self) -> None:
        if self._download_popup is not None and self._download_popup.winfo_exists():
            self._download_popup.destroy()
        self._download_popup = None
        self._download_progress_label = None
        self._download_speed_label = None
        self._download_progress_bar = None
        self._download_started_at = None
        self.update()

    def _show_update_progress_popup(self, instance_name: str, target_folder: Path) -> None:
        self._close_update_progress_popup()

        popup = ctk.CTkToplevel(self)
        popup.title("AEM Update Progress")
        popup.geometry("760x360")
        popup.minsize(640, 320)
        popup.transient(self)
        popup.lift()

        frame = ctk.CTkFrame(popup, corner_radius=14)
        frame.pack(fill="both", expand=True, padx=14, pady=14)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)

        title = ctk.CTkLabel(
            frame,
            text=f"Updating {instance_name}",
            font=ctk.CTkFont(size=16, weight="bold"),
            anchor="w",
            justify="left",
        )
        title.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 6))

        status_label = ctk.CTkLabel(
            frame,
            text=f"Prepared folder: {target_folder}",
            anchor="w",
            justify="left",
            text_color=("#475569", "#cbd5e1"),
        )
        status_label.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 8))

        textbox = ctk.CTkTextbox(frame, wrap="word")
        textbox.grid(row=2, column=0, sticky="nsew", padx=14, pady=(0, 10))
        textbox.configure(state="disabled")

        close_button = ctk.CTkButton(
            frame,
            text="Close",
            width=110,
            command=self._close_update_progress_popup,
        )
        close_button.grid(row=3, column=0, sticky="e", padx=14, pady=(0, 12))

        self._update_popup = popup
        self._update_popup_status_label = status_label
        self._update_popup_textbox = textbox
        self.update_idletasks()

    def _set_update_progress_status(self, text: str) -> None:
        if self._update_popup is None or not self._update_popup.winfo_exists():
            return
        if self._update_popup_status_label is not None:
            self._update_popup_status_label.configure(text=text)
        self.update_idletasks()

    def _append_update_progress_event(self, level: str, message: str) -> None:
        if self._update_popup is None or not self._update_popup.winfo_exists():
            return
        if self._update_popup_textbox is None:
            return

        timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"{timestamp} [{level}] {message}\n"
        self._update_popup_textbox.configure(state="normal")
        self._update_popup_textbox.insert("end", line)
        self._update_popup_textbox.see("end")
        self._update_popup_textbox.configure(state="disabled")
        self.update_idletasks()

    def _close_update_progress_popup(self) -> None:
        if self._update_popup is not None and self._update_popup.winfo_exists():
            self._update_popup.destroy()
        self._update_popup = None
        self._update_popup_status_label = None
        self._update_popup_textbox = None

    # ------------------------------------------------------------------
    # Playwright Chromium install helpers
    # ------------------------------------------------------------------

    def _is_chromium_installed(self) -> bool:
        """Return True if Playwright's Chromium executable is present."""
        previous_env, _ = self._ctx.updater_service.with_playwright_env()
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                return Path(pw.chromium.executable_path).exists()
        except Exception:
            return False
        finally:
            self._ctx.updater_service.restore_playwright_env(previous_env)

    def _ask_install_chromium(self) -> bool:
        """Ask the user whether to install Playwright Chromium. Runs on UI thread."""
        return messagebox.askyesno(
            title="Playwright Chromium not found",
            message=(
                "Playwright Chromium is not installed in this environment.\n\n"
                "It is required to download the AEM SDK.\n"
                "Do you want to install it now?"
            ),
            parent=self,
        )

    def _show_chromium_install_popup(self) -> None:
        """Create the Chromium installation progress popup (UI thread)."""
        if hasattr(self, "_chromium_install_popup") and self._chromium_install_popup is not None:
            try:
                if self._chromium_install_popup.winfo_exists():
                    return
            except Exception:
                pass

        popup = ctk.CTkToplevel(self)
        popup.title("Install Playwright Chromium")
        popup.geometry("640x340")
        popup.minsize(520, 260)
        popup.transient(self)
        popup.lift()

        frame = ctk.CTkFrame(popup, corner_radius=14)
        frame.pack(fill="both", expand=True, padx=14, pady=14)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)

        status_label = ctk.CTkLabel(
            frame,
            text="Downloading Chromium...",
            anchor="w",
            justify="left",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        status_label.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 6))

        textbox = ctk.CTkTextbox(frame, wrap="word")
        textbox.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 10))
        textbox.configure(state="disabled")

        progress_bar = ctk.CTkProgressBar(frame, mode="indeterminate")
        progress_bar.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 10))
        progress_bar.start()

        close_button = ctk.CTkButton(
            frame,
            text="Close",
            width=120,
            state="disabled",
            command=self._close_chromium_install_popup,
        )
        close_button.grid(row=3, column=0, sticky="e", padx=14, pady=(0, 14))

        self._chromium_install_popup = popup
        self._chromium_install_status_label = status_label
        self._chromium_install_textbox = textbox
        self._chromium_install_progress_bar = progress_bar
        self._chromium_install_close_button = close_button
        self.update_idletasks()

    def _append_chromium_install_output(self, line: str) -> None:
        """Append a line to the Chromium install textbox (UI thread)."""
        tb = getattr(self, "_chromium_install_textbox", None)
        if tb is None:
            return
        popup = getattr(self, "_chromium_install_popup", None)
        if popup is None or not popup.winfo_exists():
            return
        tb.configure(state="normal")
        tb.insert("end", line if line.endswith("\n") else line + "\n")
        tb.see("end")
        tb.configure(state="disabled")
        self.update_idletasks()

    def _finish_chromium_install_popup(self, success: bool) -> None:
        """Update the popup when install finishes (UI thread)."""
        pb = getattr(self, "_chromium_install_progress_bar", None)
        if pb is not None:
            try:
                pb.stop()
                pb.configure(mode="determinate")
                pb.set(1.0 if success else 0.0)
            except Exception:
                pass
        lbl = getattr(self, "_chromium_install_status_label", None)
        if lbl is not None:
            try:
                lbl.configure(
                    text="Chromium installed successfully." if success
                    else "Installation failed. Check the output."
                )
            except Exception:
                pass
        close_button = getattr(self, "_chromium_install_close_button", None)
        if close_button is not None:
            try:
                close_button.configure(state="normal")
            except Exception:
                pass
        self.update_idletasks()

    def _close_chromium_install_popup(self) -> None:
        popup = getattr(self, "_chromium_install_popup", None)
        if popup is not None:
            try:
                if popup.winfo_exists():
                    popup.destroy()
            except Exception:
                pass
        self._chromium_install_popup = None
        self._chromium_install_status_label = None
        self._chromium_install_textbox = None
        self._chromium_install_progress_bar = None
        self._chromium_install_close_button = None

    def _install_chromium_with_progress(self) -> bool:
        """
        Run ``playwright install chromium`` in a subprocess, streaming output
        to the install popup.  Must be called from a background thread.
        Returns True on success.
        """
        self._chromium_install_last_output = []
        self._dispatch_to_ui(self._show_chromium_install_popup)
        try:
            command: list[str]
            env = self._ctx.updater_service.build_playwright_env()

            if getattr(sys, "frozen", False):
                # In frozen builds, sys.executable points to this app binary.
                # Use Playwright's bundled node+cli instead of `-m playwright`.
                from playwright._impl._driver import (
                    compute_driver_executable,
                    get_driver_env,
                )

                driver_executable, driver_cli = compute_driver_executable()
                command = [driver_executable, driver_cli, "install", "chromium"]
                env = self._ctx.updater_service.build_playwright_env(get_driver_env())
            else:
                command = [sys.executable, "-m", "playwright", "install", "chromium"]

            self._dispatch_to_ui(
                self._append_chromium_install_output,
                f"Running: {' '.join(command)}",
            )
            self._dispatch_to_ui(
                self._append_chromium_install_output,
                f"PLAYWRIGHT_BROWSERS_PATH={env.get('PLAYWRIGHT_BROWSERS_PATH', '')}",
            )

            popen_kwargs: dict[str, object] = {
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "text": True,
                "env": env,
            }
            if os.name == "nt":
                # Prevent a transient cmd window when launching installer from GUI app.
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                popen_kwargs["startupinfo"] = startupinfo
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW

            proc = subprocess.Popen(command, **popen_kwargs)
            for line in proc.stdout:  # type: ignore[union-attr]
                line_text = line.rstrip()
                self._chromium_install_last_output.append(line_text)
                if len(self._chromium_install_last_output) > 25:
                    self._chromium_install_last_output = self._chromium_install_last_output[-25:]
                self._dispatch_to_ui(self._append_chromium_install_output, line_text)
            proc.wait()
            success = proc.returncode == 0
            if not success:
                self._chromium_install_last_output.append(
                    f"Installer exited with code {proc.returncode}"
                )
        except Exception as exc:
            self._chromium_install_last_output.append(f"Error during installation: {exc}")
            self._dispatch_to_ui(
                self._append_chromium_install_output,
                f"Error during installation: {exc}",
            )
            success = False
        self._dispatch_to_ui(self._finish_chromium_install_popup, success)
        return success

    def _ensure_chromium_available(self) -> bool:
        """
        Check for Chromium; if missing, ask the user and install.
        Must be called from a background thread.
        Returns True if Chromium is (now) available.
        """
        if self._is_chromium_installed():
            return True

        should_install = bool(self._call_on_ui_thread(self._ask_install_chromium))
        if not should_install:
            return False

        success = self._install_chromium_with_progress()
        if success:
            # Small pause so the user can read the success message
            time.sleep(1.5)
            self._dispatch_to_ui(self._close_chromium_install_popup)
            # Some environments (especially frozen builds) can report
            # inconsistent browser paths immediately after installation.
            # Trust the installer exit code and let the real download flow
            # surface any runtime Playwright error with details.
            return True

        output_tail = "\n".join(self._chromium_install_last_output[-6:]).strip()
        if not output_tail:
            output_tail = "No output captured from installer."
        self._dispatch_to_ui(
            messagebox.showerror,
            "Playwright Chromium installation failed",
            (
                "Could not install Playwright Chromium automatically.\n\n"
                "You can retry from the Update button, or install manually with:\n"
                f"{sys.executable} -m playwright install chromium\n\n"
                f"Last installer output:\n{output_tail}"
            ),
            parent=self,
        )
        return False

    def _ask_oak_upgrade_confirmation(self, instance_name: str, target_folder: Path) -> bool:
        return messagebox.askyesno(
            title="Oak Upgrade",
            message=(
                f"Download completed for {instance_name}.\n\n"
                f"Prepared folder:\n{target_folder}\n\n"
                "Do you want to run Oak Upgrade now?"
            ),
            parent=self,
        )

    def _ask_secrets_transfer_confirmation(
        self, instance_name: str, secrets_dir: Path
    ) -> bool:
        return messagebox.askyesno(
            title="Transfer Secrets Folder",
            message=(
                f"A secrets directory has been detected for {instance_name}:\n\n"
                f"{secrets_dir}\n\n"
                "Do you want to copy the secrets folder to the new instance?"
            ),
            parent=self,
        )

    @staticmethod
    def _resolve_secrets_dir(instance_path: Path) -> Path | None:
        """Read sling.properties and resolve the configured secrets directory, if any."""
        sling_properties = instance_path / "crx-quickstart" / "conf" / "sling.properties"
        if not sling_properties.exists():
            return None
        try:
            text = sling_properties.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(
                "org.apache.felix.configadmin.plugin.interpolation.secretsdir="
            ):
                raw_value = stripped.split("=", 1)[1].strip()
                sling_home = str(instance_path / "crx-quickstart")
                resolved = raw_value.replace("${sling.home}", sling_home)
                return Path(resolved).expanduser().resolve()
        return None

    @staticmethod
    def _extract_secrets_dir_property_line(instance_path: Path) -> str | None:
        """Read sling.properties and return the full secretsdir property line, if present."""
        sling_properties = instance_path / "crx-quickstart" / "conf" / "sling.properties"
        if not sling_properties.exists():
            return None

        try:
            text = sling_properties.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None

        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(
                "org.apache.felix.configadmin.plugin.interpolation.secretsdir="
            ):
                return stripped
        return None

    @staticmethod
    def _upsert_secrets_dir_property_line(instance_path: Path, property_line: str) -> None:
        """Insert or replace the secretsdir property in the target sling.properties file."""
        sling_properties = instance_path / "crx-quickstart" / "conf" / "sling.properties"
        sling_properties.parent.mkdir(parents=True, exist_ok=True)

        try:
            existing_text = sling_properties.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            existing_text = ""

        lines = existing_text.splitlines()
        key_prefix = "org.apache.felix.configadmin.plugin.interpolation.secretsdir="
        replaced = False

        for index, line in enumerate(lines):
            if line.strip().startswith(key_prefix):
                if not replaced:
                    lines[index] = property_line
                    replaced = True
                else:
                    lines[index] = ""

        normalized_lines = [line for line in lines if line != ""]
        if not replaced:
            normalized_lines.append(property_line)

        output = "\n".join(normalized_lines).rstrip("\n") + "\n"
        sling_properties.write_text(output, encoding="utf-8")

    def _update_selected_instance(self) -> None:
        if self._is_updating_instance:
            return

        selected = self._tree.selection()
        if not selected:
            self._update_instance_button.configure(state="disabled")
            return

        item_id = selected[0]
        row = self._rows_by_id.get(item_id)
        instance = self._instances_by_id.get(item_id)
        if row is None or instance is None:
            self._set_detail_hint_text("Cannot resolve selected instance.")
            self._update_instance_button.configure(state="disabled")
            return

        if row.get("updated") != "No":
            self._set_detail_hint_text("Instance is already up to date.")
            self._update_instance_button.configure(state="disabled")
            return

        latest_verified = self._ctx.state_repository.load_version(
            key="latest_verified_aem_version"
        )
        if not latest_verified:
            self._set_detail_hint_text("Run 'Check AEM' first to verify the latest version.")
            return

        feature_train = self._ctx.local_instance_service.extract_feature_train(latest_verified)
        maintenance_number = self._ctx.local_instance_service.extract_maintenance_number(
            latest_verified
        )
        if feature_train is None or maintenance_number is None:
            self._set_detail_hint_text(f"Cannot parse verified version: {latest_verified}")
            return

        instance_name = instance.name or instance.instance_dir().name
        self._is_updating_instance = True
        self._update_instance_button.configure(state="disabled", text="Updating...")
        self._set_detail_hint_text(f"Preparing update for {instance_name}...")
        self.update_idletasks()

        thread = threading.Thread(
            target=self._update_selected_instance_worker,
            args=(item_id, row, instance, instance_name, latest_verified, feature_train, maintenance_number),
            name="update-instance",
            daemon=True,
        )
        thread.start()

    def _update_selected_instance_worker(
        self,
        item_id: str,
        row: dict[str, str],
        instance: AemInstance,
        instance_name: str,
        latest_verified: str,
        feature_train: str,
        maintenance_number: int,
    ) -> None:

        try:
            sdk_jar = None
            cached_aem_sdk_version = self._ctx.state_repository.load_version(
                key="cached_aem_sdk_version"
            )
            if cached_aem_sdk_version == latest_verified:
                sdk_jar = self._ctx.updater_service.get_cached_sdk_jar(
                    feature_train,
                    maintenance_number,
                )

            if sdk_jar is None:
                if not self._ensure_chromium_available():
                    self._dispatch_to_ui(
                        self._set_detail_hint_text,
                        "Download canceled: Playwright Chromium not available.",
                    )
                    return

                self._dispatch_to_ui(
                    self._set_detail_hint_text,
                    f"Downloading SDK for {instance_name}...",
                )
                self._dispatch_to_ui(self._show_download_popup, instance_name)
                sdk_jar = self._ctx.updater_service.download_sdk_jar(
                    feature_train,
                    maintenance_number,
                    progress_callback=lambda downloaded, total: self._dispatch_to_ui(
                        self._update_download_popup_progress,
                        downloaded,
                        total,
                    ),
                )
                self._dispatch_to_ui(self._close_download_popup)

            self._ctx.state_repository.save_version(
                latest_verified,
                key="cached_aem_sdk_version",
            )

            target_jar = self._ctx.updater_service.prepare_instance_update(instance, sdk_jar)
            self._dispatch_to_ui(
                self._show_update_progress_popup,
                instance_name,
                target_jar.parent,
            )
            self._dispatch_to_ui(
                self._set_update_progress_status,
                "Starting prepared AEM instance...",
            )
            pid = self._ctx.updater_service.start_prepared_instance(
                target_jar,
                status_callback=lambda level, message: self._dispatch_to_ui(
                    self._append_update_progress_event,
                    level,
                    message,
                ),
            )
            self._dispatch_to_ui(
                self._set_update_progress_status,
                "Waiting for AEM initialization...",
            )
            initialized = self._ctx.updater_service.wait_prepared_instance_initialized(
                pid,
                status_callback=lambda level, message: self._dispatch_to_ui(
                    self._append_update_progress_event,
                    level,
                    message,
                ),
            )
            self._dispatch_to_ui(
                self._set_update_progress_status,
                "Stopping prepared AEM instance...",
            )
            self._ctx.updater_service.stop_prepared_instance(
                pid,
                status_callback=lambda level, message: self._dispatch_to_ui(
                    self._append_update_progress_event,
                    level,
                    message,
                ),
            )
            self._dispatch_to_ui(
                self._set_update_progress_status,
                "Prepared instance stopped.",
            )

            if initialized:
                should_run_oak_upgrade = bool(self._call_on_ui_thread(
                    self._ask_oak_upgrade_confirmation,
                    instance_name,
                    target_jar.parent,
                ))
                if should_run_oak_upgrade:
                    self._dispatch_to_ui(
                        self._set_detail_hint_text,
                        f"Transferring content for {instance_name}...",
                    )
                    self._ctx.updater_service.run_oak_upgrade(instance, target_jar.parent)

                instance_resolved_path = instance.instance_dir()
                secrets_dir = self._resolve_secrets_dir(instance_resolved_path)
                secrets_property_line = self._extract_secrets_dir_property_line(
                    instance_resolved_path
                )
                secrets_copied = False
                if secrets_dir is not None and secrets_dir.exists():
                    should_copy_secrets = bool(self._call_on_ui_thread(
                        self._ask_secrets_transfer_confirmation,
                        instance_name,
                        secrets_dir,
                    ))
                    if should_copy_secrets:
                        self._dispatch_to_ui(
                            self._set_detail_hint_text,
                            f"Copying secrets folder for {instance_name}..."
                        )
                        relative_to_instance = secrets_dir.relative_to(
                            instance_resolved_path
                        )
                        target_secrets_dir = target_jar.parent / relative_to_instance
                        target_secrets_dir.parent.mkdir(parents=True, exist_ok=True)
                        if target_secrets_dir.exists():
                            shutil.rmtree(target_secrets_dir)
                        shutil.copytree(secrets_dir, target_secrets_dir)

                        if secrets_property_line:
                            self._upsert_secrets_dir_property_line(
                                target_jar.parent,
                                secrets_property_line,
                            )
                        secrets_copied = True

                self._dispatch_to_ui(
                    self._set_detail_hint_text,
                    f"Finalizing update for {instance_name}...",
                )
                backup_path = self._ctx.updater_service.swap_instance_folders(
                    instance, target_jar.parent
                )
                oak_note = "" if should_run_oak_upgrade else " (Oak Upgrade skipped)"
                secrets_note = ", secrets copied" if secrets_copied else ""
                self._dispatch_to_ui(
                    self._set_detail_hint_text,
                    (
                        f"Update complete for {instance_name}{oak_note}{secrets_note}. "
                        f"Backup: {backup_path.name}"
                    ),
                )
                self._dispatch_to_ui(
                    self._append_update_progress_event,
                    "INFO",
                    f"Update complete for {instance_name}. Backup: {backup_path.name}",
                )
                self._dispatch_to_ui(
                    self._set_update_progress_status,
                    "Update completed.",
                )
            else:
                self._dispatch_to_ui(
                    self._set_detail_hint_text,
                    (
                        f"Prepared but initialization timed out for {instance_name}. "
                        f"Folder: {target_jar.parent}"
                    ),
                )
                self._dispatch_to_ui(
                    self._append_update_progress_event,
                    "WARNING",
                    (
                        f"Prepared but initialization timed out for {instance_name}. "
                        f"Folder: {target_jar.parent}"
                    ),
                )
                self._dispatch_to_ui(
                    self._set_update_progress_status,
                    "Initialization timeout.",
                )

            self._dispatch_to_ui(self._load_instances)
        except Exception as exc:
            self._dispatch_to_ui(self._close_download_popup)
            self._dispatch_to_ui(
                self._append_update_progress_event,
                "ERROR",
                f"Update failed: {self._format_update_error(exc)}",
            )
            self._dispatch_to_ui(self._set_update_progress_status, "Update failed.")
            self._dispatch_to_ui(
                self._set_detail_hint_text,
                f"Update failed: {self._format_update_error(exc)}",
            )
        finally:
            self._dispatch_to_ui(self._finish_update_selected_instance, item_id)

    def _finish_update_selected_instance(self, item_id: str) -> None:
        self._is_updating_instance = False
        self._close_download_popup()
        if item_id in self._tree.get_children():
            self._tree.selection_set(item_id)
            self._tree.focus(item_id)

        selected_after = self._tree.selection()
        if selected_after:
            selected_row = self._rows_by_id.get(selected_after[0])
            can_update = selected_row is not None and selected_row.get("updated") == "No"
            self._update_instance_button.configure(
                state="normal" if can_update else "disabled",
                text="Update instance",
            )
            self._handle_selection(None)
            return

        self._update_instance_button.configure(state="disabled", text="Update instance")

    def _format_update_error(self, exc: Exception) -> str:
        message = str(exc).strip()
        lowered = message.lower()
        if "playwright" in lowered and (
            "executable doesn't exist" in lowered
            or "browser is missing" in lowered
        ):
            if "expected executable:" in lowered:
                return message
            return (
                "Playwright Chromium non installato. "
                "Esegui: python -m playwright install chromium"
            )

        first_line = message.splitlines()[0] if message else "unknown error"
        return first_line

    def _resolve_update_status(
        self,
        local_version: str | None,
        latest_verified: str | None,
    ) -> str:
        if not local_version:
            return "Unknown"
        if not latest_verified:
            return "Unknown"

        local_feature = self._ctx.local_instance_service.extract_feature_train(local_version)
        latest_feature = self._ctx.local_instance_service.extract_feature_train(latest_verified)
        if local_feature is None or latest_feature is None:
            return "Unknown"

        local_feature_tuple = self._ctx.local_instance_service.feature_train_to_tuple(local_feature)
        latest_feature_tuple = self._ctx.local_instance_service.feature_train_to_tuple(latest_feature)
        if local_feature_tuple is None or latest_feature_tuple is None:
            return "Unknown"

        if local_feature_tuple != latest_feature_tuple:
            return "No"

        local_maintenance = self._ctx.local_instance_service.extract_maintenance_number(
            local_version
        )
        latest_maintenance = self._ctx.local_instance_service.extract_maintenance_number(
            latest_verified
        )
        if local_maintenance is None or latest_maintenance is None:
            return "Unknown"

        return "Yes" if local_maintenance == latest_maintenance else "No"


def launch_gui(ctx, instances_file: str | None = None) -> int:
    app = InstancesDashboard(ctx, instances_file=instances_file)
    app.mainloop()
    return 0