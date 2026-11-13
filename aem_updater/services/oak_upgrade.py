"""Content migration between two AEM repositories with Apache Jackrabbit oak-upgrade."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from pathlib import Path

from aem_updater.paths import RESOURCES_DIR
from aem_updater.services.process_utils import find_java, hidden_window_kwargs

logger = logging.getLogger(__name__)

REPOSITORY_RELATIVE = Path("crx-quickstart") / "repository"


class OakUpgradeError(RuntimeError):
    pass


def find_oak_upgrade_jar() -> Path:
    jars = sorted(RESOURCES_DIR.glob("oak-upgrade-*.jar"))
    if not jars:
        raise FileNotFoundError(f"oak-upgrade jar not found in {RESOURCES_DIR}")
    return jars[-1]


def run_oak_upgrade(
    source_instance_dir: Path,
    target_instance_dir: Path,
    on_output: Callable[[str], None],
) -> None:
    """Copy ``/content`` (with binaries and versions) from source to target repository.

    Both instances must be stopped.
    """
    source_repo = source_instance_dir / REPOSITORY_RELATIVE
    target_repo = target_instance_dir.expanduser().resolve() / REPOSITORY_RELATIVE
    source_datastore = source_repo / "datastore"
    target_datastore = target_repo / "datastore"

    if not source_repo.exists():
        raise FileNotFoundError(f"Source repository not found: {source_repo}")
    if not source_datastore.exists():
        raise FileNotFoundError(f"Source datastore not found: {source_datastore}")
    target_datastore.mkdir(parents=True, exist_ok=True)

    command = [
        find_java(),
        "-jar",
        str(find_oak_upgrade_jar()),
        str(source_repo),
        str(target_repo),
        "--copy-binaries",
        f"--src-datastore={source_datastore}",
        f"--datastore={target_datastore}",
        "--copy-versions=true",
        "--copy-orphaned-versions=false",
        "--include-paths=/content",
    ]
    logger.info("Running oak-upgrade: %s -> %s", source_repo, target_repo)

    process = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        **hidden_window_kwargs(),
    )
    assert process.stdout is not None
    for line in process.stdout:
        line = line.rstrip()
        if line:
            logger.info("[oak-upgrade] %s", line)
            on_output(line)

    return_code = process.wait()
    if return_code != 0:
        raise OakUpgradeError(f"oak-upgrade failed with exit code {return_code}")
    logger.info("oak-upgrade completed")
