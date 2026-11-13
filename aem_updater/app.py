"""Application bootstrap: configuration, logging, GUI and fatal error reporting."""

from __future__ import annotations

import logging
import sys

from aem_updater import APP_TITLE, __version__
from aem_updater.config import load_config, migrate_legacy_files
from aem_updater.context import build_app_context
from aem_updater.logging_setup import configure_logging


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if "--version" in args:
        _print(f"{APP_TITLE} {__version__}")
        return 0
    if "--self-check" in args:
        return self_check()

    try:
        config = load_config()
    except ValueError as exc:
        _show_fatal_error(str(exc))
        return 2

    logger = configure_logging(config.log_level, config.log_file)
    logger.info("Starting %s %s (data folder: %s)", APP_TITLE, __version__, config.data_dir)
    migrate_legacy_files(config)

    try:
        from aem_updater.gui.main_window import run_gui

        return run_gui(build_app_context(config))
    except KeyboardInterrupt:
        logger.warning("Interrupted by user")
        return 130
    except Exception as exc:
        logger.exception("Fatal error")
        _show_fatal_error(f"{exc}\n\nDetails in the log file:\n{config.log_file}")
        return 1


def self_check() -> int:
    """Verify, without opening the GUI, that the build contains everything it needs.

    Used by the build pipeline on the frozen executable; exit code 0 means OK.
    """
    from pathlib import Path

    checks = []
    try:
        import tkinter

        import customtkinter  # noqa: F401

        checks.append(f"Tk {tkinter.TkVersion}")

        from aem_updater.services.oak_upgrade import find_oak_upgrade_jar

        checks.append(f"oak-upgrade: {find_oak_upgrade_jar().name}")

        from playwright._impl._driver import compute_driver_executable

        node, cli = compute_driver_executable()
        if not (Path(node).is_file() and Path(cli).is_file()):
            raise FileNotFoundError(f"Playwright driver missing: {node}, {cli}")
        checks.append("Playwright driver")
    except Exception as exc:
        _print(f"SELF-CHECK FAILED: {exc!r}")
        return 1
    _print(f"Self-check OK ({APP_TITLE} {__version__}): " + ", ".join(checks))
    return 0


def _print(message: str) -> None:
    # Windowed executables have no stdout.
    stream = sys.stdout or sys.stderr
    if stream is not None:
        print(message, file=stream)


def _show_fatal_error(message: str) -> None:
    """Report an error even when there is no console (windowed executable)."""
    logging.getLogger(__name__).error(message)
    if sys.stderr is not None:
        print(f"{APP_TITLE}: {message}", file=sys.stderr)
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror(APP_TITLE, message, parent=root)
        root.destroy()
    except Exception:
        pass
