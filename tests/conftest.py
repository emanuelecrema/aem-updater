from __future__ import annotations

from pathlib import Path

import pytest

from aem_updater.core.instance import AemInstance


def write_sling_properties(instance_dir: Path, content: str) -> Path:
    path = instance_dir / "crx-quickstart" / "conf" / "sling.properties"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


@pytest.fixture
def instance_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "author"
    directory.mkdir()
    (directory / "aem-author-p4502.jar").write_bytes(b"old jar")
    write_sling_properties(directory, "sling.run.modes=author\naem.version=2026.3.24893\n")
    return directory


@pytest.fixture
def instance(instance_dir: Path) -> AemInstance:
    return AemInstance(path=str(instance_dir), name="Local author")
