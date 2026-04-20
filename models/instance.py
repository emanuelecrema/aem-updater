from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class AemInstance:
    path: str
    name: Optional[str] = None

    def resolved_path(self) -> Path:
        return Path(self.path).expanduser().resolve()

    def instance_dir(self) -> Path:
        resolved = self.resolved_path()
        return resolved.parent if resolved.is_file() else resolved

    def jar_path(self) -> Optional[Path]:
        resolved = self.resolved_path()
        if resolved.is_file():
            return resolved

        default_name = resolved / "aem-sdk-quickstart.jar"
        if default_name.exists():
            return default_name

        candidates = sorted(resolved.glob("*.jar"))
        if not candidates:
            return None

        for candidate in candidates:
            lowered = candidate.name.lower()
            if "quickstart" in lowered or "aem-sdk" in lowered:
                return candidate

        return candidates[0]
