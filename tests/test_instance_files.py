from __future__ import annotations

from pathlib import Path

import pytest

from aem_updater.core.instance import AemInstance
from aem_updater.services import instance_files
from aem_updater.services.local_instance_service import sling_properties_path
from tests.conftest import write_sling_properties

SECRETS_KEY = instance_files.SECRETS_DIR_KEY


@pytest.fixture
def sdk_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "cache"
    directory.mkdir()
    (directory / "aem-sdk-quickstart.jar").write_bytes(b"new jar")
    (directory / "aem-sdk-2026.3.25194.20260330T181734Z-260300.zip").write_bytes(b"big archive")
    (directory / "something.zip.part").write_bytes(b"partial")
    (directory / "dispatcher-tools").mkdir()
    (directory / "dispatcher-tools" / "run.sh").write_text("#!/bin/sh")
    return directory


def test_prepare_new_instance_copies_sdk_package(instance: AemInstance, sdk_dir: Path):
    jar = instance_files.prepare_new_instance(instance, sdk_dir / "aem-sdk-quickstart.jar")

    target = instance.instance_dir.parent / "author-new"
    assert jar == target / "aem-sdk-quickstart.jar"
    assert jar.read_bytes() == b"new jar"
    assert (target / "dispatcher-tools" / "run.sh").exists()
    assert not any(target.glob("*.zip")), "the main SDK archive must not be copied"
    assert not any(target.glob("*.part"))


def test_prepare_new_instance_discards_leftovers(instance: AemInstance, sdk_dir: Path):
    stale = instance.instance_dir.parent / "author-new" / "crx-quickstart" / "repository"
    stale.mkdir(parents=True)

    instance_files.prepare_new_instance(instance, sdk_dir / "aem-sdk-quickstart.jar")

    assert not stale.exists()


def test_swap_instance_folders(instance: AemInstance, tmp_path: Path):
    new_dir = tmp_path / "author-new"
    new_dir.mkdir()
    (new_dir / "marker").write_text("new")

    backup = instance_files.swap_instance_folders(instance, new_dir)

    assert backup.name.startswith("author_backup_")
    assert (backup / "aem-author-p4502.jar").exists()
    assert (tmp_path / "author" / "marker").read_text() == "new"
    assert not new_dir.exists()


def test_swap_restores_original_when_new_folder_is_missing(instance: AemInstance, tmp_path: Path):
    with pytest.raises(OSError):
        instance_files.swap_instance_folders(instance, tmp_path / "does-not-exist")
    assert (tmp_path / "author" / "aem-author-p4502.jar").exists()


def test_secrets_inside_instance_are_copied(instance_dir: Path, tmp_path: Path):
    write_sling_properties(instance_dir, f"a=1\n{SECRETS_KEY}=${{sling.home}}/secretsdir\n")
    secrets_dir = instance_dir / "crx-quickstart" / "secretsdir"
    secrets_dir.mkdir()
    (secrets_dir / "token").write_text("s3cr3t")
    target = tmp_path / "author-new"
    write_sling_properties(target, "a=2\n")

    secrets = instance_files.find_secrets_config(instance_dir)
    assert secrets is not None and secrets.inside_instance
    instance_files.transfer_secrets(secrets, instance_dir, target)

    assert (target / "crx-quickstart" / "secretsdir" / "token").read_text() == "s3cr3t"
    properties = sling_properties_path(target).read_text()
    assert properties == f"a=2\n{SECRETS_KEY}=${{sling.home}}/secretsdir\n"


def test_secrets_outside_instance_only_copy_the_setting(instance_dir: Path, tmp_path: Path):
    external = tmp_path / "shared-secrets"
    external.mkdir()
    escaped = str(external).replace("\\", "\\\\").replace(":", "\\:")
    write_sling_properties(instance_dir, f"{SECRETS_KEY}={escaped}\n")
    target = tmp_path / "author-new"

    secrets = instance_files.find_secrets_config(instance_dir)
    assert secrets is not None
    assert secrets.directory == external.resolve()
    assert not secrets.inside_instance

    instance_files.transfer_secrets(secrets, instance_dir, target)
    assert f"{SECRETS_KEY}={escaped}" in sling_properties_path(target).read_text()
    assert not (target / "shared-secrets").exists()


def test_missing_secrets_folder_is_ignored(instance_dir: Path):
    write_sling_properties(instance_dir, f"{SECRETS_KEY}=${{sling.home}}/missing\n")
    assert instance_files.find_secrets_config(instance_dir) is None
