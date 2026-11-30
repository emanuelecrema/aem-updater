"""Wiring of the application services (simple manual dependency injection)."""

from __future__ import annotations

from dataclasses import dataclass

from aem_updater.config import Config
from aem_updater.services.http_client import HttpClient
from aem_updater.services.local_instance_service import LocalInstanceService
from aem_updater.services.oak_upgrade_jar import OakUpgradeJarProvider
from aem_updater.services.playwright_env import PlaywrightEnvironment
from aem_updater.services.release_service import AdobeReleaseService
from aem_updater.services.sdk_service import SdkCache, SdkDownloader
from aem_updater.services.update_workflow import UpdateWorkflow
from aem_updater.services.version_checker import VersionChecker
from aem_updater.storage.instances_repository import InstancesRepository
from aem_updater.storage.state_repository import StateRepository


@dataclass(frozen=True)
class AppContext:
    config: Config
    state_repository: StateRepository
    instances_repository: InstancesRepository
    local_instance_service: LocalInstanceService
    version_checker: VersionChecker
    update_workflow: UpdateWorkflow


def build_app_context(config: Config) -> AppContext:
    state_repository = StateRepository(config.state_file)
    playwright_env = PlaywrightEnvironment(config.playwright_browsers_dir)
    sdk_cache = SdkCache(config.sdk_cache_dir)

    release_service = AdobeReleaseService(
        http_client=HttpClient(timeout=config.http_timeout_seconds, user_agent=config.user_agent),
        release_notes_url=config.release_notes_url,
        maintenance_release_notes_url=config.maintenance_release_notes_url,
    )
    sdk_downloader = SdkDownloader(
        cache=sdk_cache,
        playwright_env=playwright_env,
        software_distribution_url=config.software_distribution_url,
        downloads_dir=config.downloads_dir,
        browser_profile_dir=config.browser_profile_dir,
        download_timeout_seconds=config.download_timeout_seconds,
        page_load_timeout_seconds=config.page_load_timeout_seconds,
    )

    oak_upgrade_jar_provider = OakUpgradeJarProvider(
        cache_dir=config.oak_upgrade_cache_dir,
        repository_url=config.maven_repository_url,
        timeout_seconds=config.http_timeout_seconds,
        user_agent=config.user_agent,
        pinned_version=config.oak_upgrade_version,
    )

    return AppContext(
        config=config,
        state_repository=state_repository,
        instances_repository=InstancesRepository(config.instances_file),
        local_instance_service=LocalInstanceService(),
        version_checker=VersionChecker(release_service, state_repository, sdk_cache),
        update_workflow=UpdateWorkflow(
            config=config,
            state_repository=state_repository,
            sdk_cache=sdk_cache,
            sdk_downloader=sdk_downloader,
            playwright_env=playwright_env,
            oak_upgrade_jar_provider=oak_upgrade_jar_provider,
        ),
    )
