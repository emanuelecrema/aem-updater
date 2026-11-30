"""End-to-end update of a local AEM instance to the latest SDK.

Steps:
 1. get the SDK (from cache, or download it with a browser session);
 2. prepare ``<instance>-new`` and start it once so AEM initialises the repository;
 3. stop it, optionally migrate ``/content`` with oak-upgrade and copy the secrets;
 4. swap folders: ``<instance>`` becomes a backup, ``<instance>-new`` takes its place.

The workflow is UI-agnostic: progress and questions go through an ``UpdateListener``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from aem_updater.config import Config
from aem_updater.core.instance import AemInstance
from aem_updater.core.version import AemVersion
from aem_updater.services import instance_files
from aem_updater.services.aem_process import AemProcess
from aem_updater.services.oak_upgrade import run_oak_upgrade
from aem_updater.services.oak_upgrade_jar import OakUpgradeJarProvider
from aem_updater.services.playwright_env import PlaywrightEnvironment
from aem_updater.services.process_utils import free_port, is_port_open
from aem_updater.services.sdk_service import SdkCache, SdkDownloader
from aem_updater.storage.state_repository import StateRepository

logger = logging.getLogger(__name__)


class UpdateListener(Protocol):
    def on_stage(self, message: str) -> None:
        """A new phase started (short, user-facing)."""

    def on_event(self, level: str, message: str) -> None:
        """A log line worth showing to the user."""

    def on_download_progress(self, downloaded: int, total: int) -> None:
        """Bytes downloaded so far (``total`` is 0 when unknown)."""

    def confirm(self, title: str, message: str) -> bool:
        """Ask a yes/no question; blocks until the user answers."""


@dataclass(frozen=True)
class UpdateResult:
    success: bool
    message: str
    backup_dir: Path | None = None


class UpdateWorkflow:
    def __init__(
        self,
        config: Config,
        state_repository: StateRepository,
        sdk_cache: SdkCache,
        sdk_downloader: SdkDownloader,
        playwright_env: PlaywrightEnvironment,
        oak_upgrade_jar_provider: OakUpgradeJarProvider,
    ) -> None:
        self._config = config
        self._state = state_repository
        self._sdk_cache = sdk_cache
        self._sdk_downloader = sdk_downloader
        self._playwright_env = playwright_env
        self._oak_upgrade_jar_provider = oak_upgrade_jar_provider

    def run(self, instance: AemInstance, version: AemVersion, listener: UpdateListener) -> UpdateResult:
        name = instance.display_name
        port = self._config.aem_port

        sdk_jar = self._obtain_sdk(version, listener)
        if sdk_jar is None:
            return UpdateResult(False, "Update canceled: Playwright Chromium is not available.")
        self._state.set_cached_sdk_version(version)

        if is_port_open(port):
            question = (
                f"Port {port} is in use, probably by a running AEM instance.\n\n"
                "It must be stopped to prepare and migrate the new instance. Stop it now?"
            )
            if not listener.confirm("Port in use", question):
                return UpdateResult(False, f"Update canceled: port {port} is in use.")
            listener.on_stage(f"Stopping the process on port {port}...")
            free_port(port)

        listener.on_stage("Preparing the new instance folder...")
        target_jar = instance_files.prepare_new_instance(instance, sdk_jar)
        target_dir = target_jar.parent
        listener.on_event("INFO", f"Prepared folder: {target_dir}")

        if not self._initialize_instance(target_jar, listener):
            return UpdateResult(
                False,
                f"The new instance for {name} did not initialize. Prepared folder: {target_dir}",
            )

        oak_question = (
            f"The new AEM instance for {name} is initialized.\n\n"
            f"Prepared folder:\n{target_dir}\n\n"
            "Do you want to copy /content from the current instance with Oak Upgrade?"
        )
        oak_upgraded = listener.confirm("Oak Upgrade", oak_question)
        if oak_upgraded:
            listener.on_stage("Checking for the latest oak-upgrade version...")
            oak_jar = self._oak_upgrade_jar_provider.get_jar(listener.on_download_progress, listener.on_stage)
            listener.on_event("INFO", f"Using {oak_jar.name}")
            listener.on_stage("Migrating content with Oak Upgrade...")
            run_oak_upgrade(oak_jar, instance.instance_dir, target_dir, lambda line: listener.on_event("INFO", line))

        secrets_copied = self._transfer_secrets(instance, target_dir, listener)

        listener.on_stage("Replacing the old instance...")
        backup_dir = instance_files.swap_instance_folders(instance, target_dir)

        notes = []
        if not oak_upgraded:
            notes.append("Oak Upgrade skipped")
        if secrets_copied:
            notes.append("secrets copied")
        suffix = f" ({', '.join(notes)})" if notes else ""
        message = f"{name} updated to {version}{suffix}. Backup: {backup_dir.name}"
        logger.info(message)
        return UpdateResult(True, message, backup_dir)

    def _obtain_sdk(self, version: AemVersion, listener: UpdateListener) -> Path | None:
        if self._state.get_cached_sdk_version() == version:
            cached = self._sdk_cache.find_jar(version)
            if cached is not None:
                listener.on_event("INFO", f"Using cached SDK: {cached}")
                return cached

        if not self._ensure_chromium(listener):
            return None
        listener.on_stage(f"Downloading AEM SDK {version} (log in to Adobe in the browser if asked)...")
        return self._sdk_downloader.download(version, listener.on_download_progress)

    def _ensure_chromium(self, listener: UpdateListener) -> bool:
        if self._playwright_env.is_chromium_installed():
            return True
        question = (
            "Playwright Chromium is not installed.\n\n"
            "It is needed to log in to Adobe and download the AEM SDK.\n"
            "Do you want to install it now (about 150 MB)?"
        )
        if not listener.confirm("Chromium not found", question):
            return False

        listener.on_stage("Installing Playwright Chromium...")
        result = self._playwright_env.install_chromium(lambda line: listener.on_event("INFO", line))
        if not result.success:
            raise RuntimeError(f"Playwright Chromium installation failed.\n{result.output_tail}")
        listener.on_event("INFO", "Playwright Chromium installed")
        return True

    def _initialize_instance(self, target_jar: Path, listener: UpdateListener) -> bool:
        """Start the new instance once, wait for it to be ready, then stop it."""
        config = self._config
        listener.on_stage("Starting the new AEM instance (first start takes a while)...")
        process = AemProcess.start(target_jar, config.aem_port, config.aem_debug_port, listener.on_event)
        try:
            listener.on_stage("Waiting for AEM initialization...")
            return process.wait_until_ready(config.aem_startup_timeout_seconds, status=listener.on_event)
        finally:
            listener.on_stage("Stopping the new AEM instance...")
            process.stop(config.aem_shutdown_timeout_seconds, status=listener.on_event)

    @staticmethod
    def _transfer_secrets(instance: AemInstance, target_dir: Path, listener: UpdateListener) -> bool:
        secrets = instance_files.find_secrets_config(instance.instance_dir)
        if secrets is None:
            return False

        if secrets.inside_instance:
            question = (
                f"A secrets folder is configured for {instance.display_name}:\n\n"
                f"{secrets.directory}\n\nCopy it to the new instance?"
            )
        else:
            question = (
                f"{instance.display_name} reads secrets from an external folder:\n\n"
                f"{secrets.directory}\n\nConfigure the new instance to use it too?"
            )
        if not listener.confirm("Secrets", question):
            return False

        listener.on_stage("Copying secrets configuration...")
        instance_files.transfer_secrets(secrets, instance.instance_dir, target_dir)
        return True
