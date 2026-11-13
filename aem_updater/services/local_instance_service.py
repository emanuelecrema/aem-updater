"""Inspection of AEM instances installed on this machine."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from aem_updater.core.instance import AemInstance
from aem_updater.core.properties import read_properties
from aem_updater.core.version import AemVersion, UpdateStatus, compute_update_status

SLING_PROPERTIES = Path("crx-quickstart") / "conf" / "sling.properties"


def sling_properties_path(instance_dir: Path) -> Path:
    return instance_dir / SLING_PROPERTIES


@dataclass(frozen=True)
class InstanceInfo:
    instance: AemInstance
    version_text: str | None
    update_status: UpdateStatus

    @property
    def detected(self) -> bool:
        return self.version_text is not None

    @property
    def can_update(self) -> bool:
        return self.update_status is UpdateStatus.OUTDATED


class LocalInstanceService:
    def read_version(self, instance: AemInstance) -> str | None:
        """Version declared in ``crx-quickstart/conf/sling.properties``, if any.

        Among the properties whose key contains "version", the first value that
        looks like an AEM SDK version wins; otherwise the first non-empty one.
        """
        properties = read_properties(sling_properties_path(instance.instance_dir))
        candidates = [value.strip() for key, value in properties.items() if "version" in key.lower() and value.strip()]
        for candidate in candidates:
            if AemVersion.parse(candidate) is not None:
                return candidate
        return candidates[0] if candidates else None

    def inspect(self, instance: AemInstance, latest: AemVersion | None) -> InstanceInfo:
        version_text = self.read_version(instance)
        status = compute_update_status(AemVersion.parse(version_text), latest)
        return InstanceInfo(instance=instance, version_text=version_text, update_status=status)
