from __future__ import annotations

import json
from pathlib import Path

import pytest

from aem_updater.core.instance import AemInstance
from aem_updater.core.version import AemVersion
from aem_updater.storage.instances_repository import InstancesRepository
from aem_updater.storage.state_repository import StateRepository


def test_instances_missing_file_is_empty(tmp_path: Path):
    assert InstancesRepository(tmp_path / "instances.json").load() == []


def test_instances_add_save_and_reload(tmp_path: Path):
    file_path = tmp_path / "nested" / "instances.json"
    repo = InstancesRepository(file_path)

    assert repo.add(AemInstance(path=str(tmp_path / "author"), name="Author"))
    assert repo.add(AemInstance(path=str(tmp_path / "publish")))
    assert not repo.add(AemInstance(path=str(tmp_path / "author" / ".." / "author")))

    assert json.loads(file_path.read_text(encoding="utf-8")) == [
        {"path": str(tmp_path / "author"), "name": "Author"},
        {"path": str(tmp_path / "publish")},
    ]
    assert not (file_path.parent / "instances.json.tmp").exists()


def test_instances_remove(tmp_path: Path):
    repo = InstancesRepository(tmp_path / "instances.json")
    author = AemInstance(path=str(tmp_path / "author"))
    repo.add(author)

    assert repo.remove(author)
    assert not repo.remove(author)
    assert repo.load() == []


def test_instances_skip_invalid_entries(tmp_path: Path):
    file_path = tmp_path / "instances.json"
    file_path.write_text(json.dumps([{"name": "no path"}, "junk", {"path": "~/aem"}]), encoding="utf-8")
    assert InstancesRepository(file_path).load() == [AemInstance(path="~/aem")]


@pytest.mark.parametrize("content", ['{"path": "x"}', "not json"])
def test_instances_invalid_file_raises(tmp_path: Path, content: str):
    file_path = tmp_path / "instances.json"
    file_path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        InstancesRepository(file_path).load()


def test_state_typed_accessors(tmp_path: Path):
    repo = StateRepository(tmp_path / "state.json")
    assert repo.get_latest_verified() is None

    repo.set_latest_verified(AemVersion(2026, 3, 25194))
    repo.set_cached_sdk_version(AemVersion(2026, 3, 25194))
    assert repo.get_latest_verified() == AemVersion(2026, 3, 25194)

    repo.clear_cached_sdk_version()
    assert repo.get_cached_sdk_version() is None
    assert json.loads((tmp_path / "state.json").read_text()) == {"latest_verified_aem_version": "2026.3.25194"}


def test_state_reads_files_written_by_older_versions(tmp_path: Path):
    (tmp_path / "state.json").write_text('{"latest_verified_aem_version": "2026.3.25194"}')
    assert StateRepository(tmp_path / "state.json").get_latest_verified() == AemVersion(2026, 3, 25194)


def test_corrupted_state_is_ignored(tmp_path: Path):
    (tmp_path / "state.json").write_text("{broken")
    repo = StateRepository(tmp_path / "state.json")
    assert repo.get_latest_verified() is None
    repo.set_latest_verified(AemVersion(2026, 1, 1))
    assert repo.get_latest_verified() == AemVersion(2026, 1, 1)
