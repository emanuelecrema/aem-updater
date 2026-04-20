import json
import os
from typing import Optional


class FileStateRepository:
    def __init__(self, file_path: str) -> None:
        self._file_path = file_path

    def _load_data(self) -> dict:
        if not os.path.exists(self._file_path):
            return {}
        with open(self._file_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _save_data(self, data: dict) -> None:
        with open(self._file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def load_version(self, key: str = "version") -> Optional[str]:
        return self._load_data().get(key)

    def save_version(self, version: str, key: str = "version") -> None:
        data = self._load_data()
        data[key] = version
        self._save_data(data)

    def delete_key(self, key: str) -> None:
        data = self._load_data()
        if key in data:
            del data[key]
            self._save_data(data)
