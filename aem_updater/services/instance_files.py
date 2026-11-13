"""Filesystem operations on AEM instance folders (prepare, secrets, swap)."""

from __future__ import annotations

import datetime
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from aem_updater.core.instance import AemInstance
from aem_updater.core.properties import find_property_line, read_properties, upsert_property_line
from aem_updater.services.local_instance_service import sling_properties_path
from aem_updater.services.sdk_service import PARTIAL_SUFFIX, QUICKSTART_JAR_NAME, is_main_sdk_archive

logger = logging.getLogger(__name__)

SECRETS_DIR_KEY = "org.apache.felix.configadmin.plugin.interpolation.secretsdir"


def new_instance_dir(instance: AemInstance) -> Path:
    """Working folder where the updated instance is prepared: ``<instance>-new``."""
    instance_dir = instance.instance_dir
    return instance_dir.parent / f"{instance_dir.name}-new"


def prepare_new_instance(instance: AemInstance, sdk_jar: Path) -> Path:
    """Copy the SDK package next to the instance and return the quickstart jar to start."""
    source_jar = sdk_jar.expanduser().resolve()
    if not source_jar.exists():
        raise FileNotFoundError(f"SDK jar not found: {source_jar}")

    target_dir = new_instance_dir(instance)
    if target_dir.exists():
        # Leftover of a previous failed update: never reuse a half-initialised repository.
        logger.warning("Removing leftover folder from a previous update: %s", target_dir)
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True)

    for entry in source_jar.parent.iterdir():
        if entry.is_file() and (is_main_sdk_archive(entry.name) or entry.name.endswith(PARTIAL_SUFFIX)):
            continue
        destination = target_dir / entry.name
        if entry.is_dir():
            shutil.copytree(entry, destination)
        else:
            shutil.copy2(entry, destination)

    for candidate in (target_dir / source_jar.name, target_dir / QUICKSTART_JAR_NAME):
        if candidate.exists():
            return candidate
    target_jar = target_dir / source_jar.name
    shutil.copy2(source_jar, target_jar)
    return target_jar


def swap_instance_folders(instance: AemInstance, new_dir: Path) -> Path:
    """``<instance>`` -> ``<instance>_backup_<timestamp>``, then ``new_dir`` -> ``<instance>``.

    Returns the backup folder.
    """
    instance_dir = instance.instance_dir
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = instance_dir.parent / f"{instance_dir.name}_backup_{timestamp}"

    instance_dir.rename(backup_dir)
    logger.info("Original instance moved to backup: %s", backup_dir)
    try:
        new_dir.rename(instance_dir)
    except OSError:
        # Put the original instance back so the user is never left without one.
        backup_dir.rename(instance_dir)
        raise
    logger.info("New instance installed in: %s", instance_dir)
    return backup_dir


@dataclass(frozen=True)
class SecretsConfig:
    """``secretsdir`` setting of an instance (``sling.properties``)."""

    property_line: str
    directory: Path
    inside_instance: bool


def find_secrets_config(instance_dir: Path) -> SecretsConfig | None:
    properties_file = sling_properties_path(instance_dir)
    value = read_properties(properties_file).get(SECRETS_DIR_KEY, "").strip()
    property_line = find_property_line(properties_file, SECRETS_DIR_KEY)
    if not value or not property_line:
        return None

    value = value.replace("${sling.home}", str(instance_dir / "crx-quickstart"))
    directory = Path(value).expanduser()
    if not directory.is_absolute():
        # Relative paths are resolved from the quickstart working directory.
        directory = instance_dir / directory
    directory = directory.resolve()
    if not directory.exists():
        return None
    return SecretsConfig(
        property_line=property_line,
        directory=directory,
        inside_instance=directory.is_relative_to(instance_dir.resolve()),
    )


def transfer_secrets(secrets: SecretsConfig, source_instance_dir: Path, target_instance_dir: Path) -> None:
    """Copy the secrets folder (when it lives inside the instance) and its setting."""
    if secrets.inside_instance:
        relative = secrets.directory.relative_to(source_instance_dir.resolve())
        target_secrets = target_instance_dir / relative
        if target_secrets.exists():
            shutil.rmtree(target_secrets)
        target_secrets.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(secrets.directory, target_secrets)
        logger.info("Secrets copied to %s", target_secrets)
    upsert_property_line(sling_properties_path(target_instance_dir), SECRETS_DIR_KEY, secrets.property_line)
    logger.info("secretsdir setting copied to the new instance")
