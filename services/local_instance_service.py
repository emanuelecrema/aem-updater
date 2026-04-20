import re
from pathlib import Path
from typing import Optional

from models.instance import AemInstance

_SLING_PROPS_RELATIVE = Path("crx-quickstart") / "conf" / "sling.properties"


class LocalInstanceService:
    def get_version(self, instance: AemInstance) -> Optional[str]:
        props_path = instance.instance_dir() / _SLING_PROPS_RELATIVE
        if not props_path.exists():
            return None
        content = props_path.read_text(encoding="utf-8")
        return self._extract_version(content)

    def _extract_version(self, content: str) -> Optional[str]:
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line.startswith("!"):
                continue
            key, sep, value = line.partition("=")
            if not sep:
                key, sep, value = line.partition(":")
            if not sep:
                continue
            if "version" in key.strip().lower():
                value = value.strip()
                if value:
                    return value
        return None

    def extract_maintenance_number(self, version: str) -> Optional[int]:
        # Local instance versions are often like 2026.3.24893.
        if "." in version:
            last_part = version.split(".")[-1].strip()
            if last_part.isdigit():
                return int(last_part)

        # Fallback for values like "Release 25194".
        matches = re.findall(r"\b(\d{4,6})\b", version)
        if matches:
            return int(matches[-1])
        return None

    def extract_feature_train(self, version: str) -> Optional[str]:
        # Supports values like 2026.3.24893 (local) and 2026.3.0 (cloud feature page).
        match = re.search(r"\b(\d{4}\.\d+)\.\d+\b", version)
        if match:
            return match.group(1)
        return None

    def feature_train_to_tuple(self, feature_train: str) -> Optional[tuple[int, int]]:
        year_str, sep, month_str = feature_train.partition(".")
        if not sep or not year_str.isdigit() or not month_str.isdigit():
            return None
        return (int(year_str), int(month_str))
