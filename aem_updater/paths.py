"""Filesystem locations used by the application (works from source and frozen builds)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from aem_updater import APP_NAME

# PyInstaller sets ``__file__`` inside its extraction folder, so this works for
# both source checkouts and frozen executables (see aem_updater.spec "datas").
RESOURCES_DIR = Path(__file__).resolve().parent / "resources"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def executable_dir() -> Path:
    """Folder containing the frozen executable (or the project root from source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def user_data_dir() -> Path:
    """Per-user folder for configuration, state and logs."""
    override = os.environ.get("AEM_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_NAME


def user_cache_dir() -> Path:
    """Per-user folder for large, re-downloadable files (SDK, browsers)."""
    override = os.environ.get("AEM_CACHE_DIR")
    if override:
        return Path(override).expanduser()
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Caches")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / APP_NAME
