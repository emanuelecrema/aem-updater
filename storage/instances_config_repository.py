import json
from pathlib import Path
from typing import List

from models.instance import AemInstance


class InstancesConfigRepository:
    def __init__(self, file_path: str) -> None:
        self._file_path = file_path

    def _resolve_file_path(self) -> Path:
        return Path(self._file_path).expanduser().resolve()

    def load(self) -> List[AemInstance]:
        path = self._resolve_file_path()
        if not path.exists():
            return []
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [
            AemInstance(
                path=item["path"],
                name=item.get("name"),
            )
            for item in data
        ]

    def save(self, instances: List[AemInstance]) -> None:
        path = self._resolve_file_path()
        path.parent.mkdir(parents=True, exist_ok=True)

        payload = []
        for instance in instances:
            item = {"path": instance.path}
            if instance.name:
                item["name"] = instance.name
            payload.append(item)

        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=4)
            f.write("\n")

    def add_instance(self, instance: AemInstance) -> bool:
        instances = self.load()
        candidate_path = str(Path(instance.path).expanduser().resolve())

        for existing in instances:
            existing_path = str(Path(existing.path).expanduser().resolve())
            if existing_path == candidate_path:
                return False

        instances.append(instance)
        self.save(instances)
        return True
