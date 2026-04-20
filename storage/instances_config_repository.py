import json
from pathlib import Path
from typing import List

from models.instance import AemInstance


class InstancesConfigRepository:
    def __init__(self, file_path: str) -> None:
        self._file_path = file_path

    def load(self) -> List[AemInstance]:
        path = Path(self._file_path).expanduser().resolve()
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [
            AemInstance(
                path=item["path"],
                name=item.get("name"),
            )
            for item in data
        ]
