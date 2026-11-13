"""Model for a locally configured AEM instance."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AemInstance:
    """An AEM instance, configured either by its quickstart jar or by its folder."""

    path: str
    name: str | None = None

    @property
    def resolved_path(self) -> Path:
        return Path(self.path).expanduser().resolve()

    @property
    def instance_dir(self) -> Path:
        """Folder containing ``crx-quickstart``.

        A ``.jar`` path is treated as a file even when it no longer exists:
        after an update the quickstart jar may have been renamed, but the
        instance folder is still the jar's parent.
        """
        resolved = self.resolved_path
        if resolved.suffix.lower() == ".jar" or resolved.is_file():
            return resolved.parent
        return resolved

    @property
    def display_name(self) -> str:
        return self.name or self.instance_dir.name or self.path

    def points_to(self, path: str | Path) -> bool:
        """True when this instance is configured with the given path."""
        return self.resolved_path == Path(path).expanduser().resolve()
