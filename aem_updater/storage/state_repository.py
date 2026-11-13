"""Persistent application state (``state.json``)."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from aem_updater.core.version import AemVersion
from aem_updater.storage.json_file import read_json, write_json_atomic

logger = logging.getLogger(__name__)

LATEST_VERIFIED_KEY = "latest_verified_aem_version"
CACHED_SDK_KEY = "cached_aem_sdk_version"


class StateRepository:
    """Small key/value store. Safe to use from the GUI and worker threads."""

    def __init__(self, file_path: Path) -> None:
        self._file_path = file_path
        self._lock = threading.Lock()

    # -- typed accessors ------------------------------------------------

    def get_latest_verified(self) -> AemVersion | None:
        return AemVersion.parse(self.get(LATEST_VERIFIED_KEY))

    def set_latest_verified(self, version: AemVersion) -> None:
        self.set(LATEST_VERIFIED_KEY, str(version))

    def get_cached_sdk_version(self) -> AemVersion | None:
        return AemVersion.parse(self.get(CACHED_SDK_KEY))

    def set_cached_sdk_version(self, version: AemVersion) -> None:
        self.set(CACHED_SDK_KEY, str(version))

    def clear_cached_sdk_version(self) -> None:
        self.delete(CACHED_SDK_KEY)

    # -- generic key/value ----------------------------------------------

    def get(self, key: str) -> str | None:
        with self._lock:
            value = self._load().get(key)
        return value if isinstance(value, str) else None

    def set(self, key: str, value: str) -> None:
        with self._lock:
            data = self._load()
            data[key] = value
            write_json_atomic(self._file_path, data, indent=2)

    def delete(self, key: str) -> None:
        with self._lock:
            data = self._load()
            if key in data:
                del data[key]
                write_json_atomic(self._file_path, data, indent=2)

    def _load(self) -> dict:
        try:
            data = read_json(self._file_path, {})
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Ignoring unreadable state file %s: %s", self._file_path, exc)
            return {}
        return data if isinstance(data, dict) else {}
