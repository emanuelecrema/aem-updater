"""Configured AEM instances (``instances.json``)."""

from __future__ import annotations

import logging
from pathlib import Path

from aem_updater.core.instance import AemInstance
from aem_updater.storage.json_file import read_json, write_json_atomic

logger = logging.getLogger(__name__)


class InstancesRepository:
    """Reads and writes a JSON array of ``{"path": ..., "name": ...}`` objects."""

    def __init__(self, file_path: Path) -> None:
        self._file_path = file_path

    @property
    def file_path(self) -> Path:
        return self._file_path

    def load(self) -> list[AemInstance]:
        """Load instances. Raises ``ValueError``/``OSError`` if the file is invalid."""
        data = read_json(self._file_path, [])
        if not isinstance(data, list):
            raise ValueError(f"{self._file_path} must contain a JSON array of instances")

        instances = []
        for index, item in enumerate(data):
            if not isinstance(item, dict) or not item.get("path"):
                logger.warning("Skipping invalid entry #%d in %s: %r", index, self._file_path, item)
                continue
            instances.append(AemInstance(path=str(item["path"]), name=item.get("name") or None))
        return instances

    def save(self, instances: list[AemInstance]) -> None:
        payload = []
        for instance in instances:
            item = {"path": instance.path}
            if instance.name:
                item["name"] = instance.name
            payload.append(item)
        write_json_atomic(self._file_path, payload)

    def add(self, instance: AemInstance) -> bool:
        """Add an instance. Returns False if one with the same path already exists."""
        instances = self.load()
        if any(existing.points_to(instance.path) for existing in instances):
            return False
        instances.append(instance)
        self.save(instances)
        return True

    def remove(self, instance: AemInstance) -> bool:
        """Remove the instance with the same path. Returns False if not found."""
        instances = self.load()
        remaining = [existing for existing in instances if not existing.points_to(instance.path)]
        if len(remaining) == len(instances):
            return False
        self.save(remaining)
        return True
