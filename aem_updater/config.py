"""Application configuration, overridable through ``AEM_*`` environment variables."""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from aem_updater import APP_NAME, __version__
from aem_updater.paths import executable_dir, is_frozen, user_cache_dir, user_data_dir

logger = logging.getLogger(__name__)

_ADOBE_DOCS = "https://experienceleague.adobe.com/en/docs/experience-manager-cloud-service"
DEFAULT_RELEASE_NOTES_URL = f"{_ADOBE_DOCS}/content/release-notes/release-notes/release-notes-current"
DEFAULT_MAINTENANCE_NOTES_URL = f"{_ADOBE_DOCS}/content/release-notes/maintenance/latest"
DEFAULT_MAVEN_REPOSITORY_URL = "https://repo1.maven.org/maven2"
DEFAULT_SOFTWARE_DISTRIBUTION_URL = (
    "https://experience.adobe.com/#/downloads/content/software-distribution/en/aemcloud.html"
)


@dataclass(frozen=True)
class Config:
    # Local files
    data_dir: Path
    instances_file: Path
    state_file: Path
    log_file: Path
    log_level: str

    # Adobe endpoints
    release_notes_url: str
    maintenance_release_notes_url: str
    software_distribution_url: str
    http_timeout_seconds: int
    user_agent: str

    # SDK download
    downloads_dir: Path
    sdk_cache_dir: Path
    browser_profile_dir: Path
    playwright_browsers_dir: Path
    download_timeout_seconds: int
    page_load_timeout_seconds: int

    # oak-upgrade (content migration), downloaded from Maven
    maven_repository_url: str
    oak_upgrade_cache_dir: Path
    oak_upgrade_version: str | None

    # Local AEM process used to initialise the new instance
    aem_port: int
    aem_debug_port: int
    aem_startup_timeout_seconds: int
    aem_shutdown_timeout_seconds: int


def load_config() -> Config:
    """Build the configuration. Raises ``ValueError`` on invalid environment values."""
    data_dir = user_data_dir()
    cache_dir = user_cache_dir()
    browser_profile_dir = _env_path("AEM_BROWSER_PROFILE_DIR", cache_dir / "browser-profile")

    return Config(
        data_dir=data_dir,
        instances_file=_env_path("AEM_INSTANCES_FILE", data_dir / "instances.json"),
        state_file=_env_path("AEM_STATE_FILE", data_dir / "state.json"),
        log_file=_env_path("AEM_LOG_FILE", data_dir / "aem-updater.log"),
        log_level=os.environ.get("AEM_LOG_LEVEL", "INFO"),
        release_notes_url=os.environ.get("AEM_RELEASE_NOTES_URL", DEFAULT_RELEASE_NOTES_URL),
        maintenance_release_notes_url=os.environ.get(
            "AEM_MAINTENANCE_RELEASE_NOTES_URL", DEFAULT_MAINTENANCE_NOTES_URL
        ),
        software_distribution_url=os.environ.get("AEM_SOFTWARE_DISTRIBUTION_URL", DEFAULT_SOFTWARE_DISTRIBUTION_URL),
        http_timeout_seconds=_env_int("AEM_HTTP_TIMEOUT", 30),
        user_agent=os.environ.get("AEM_USER_AGENT", f"Mozilla/5.0 (compatible; {APP_NAME}/{__version__})"),
        downloads_dir=_env_path("AEM_DOWNLOADS_DIR", Path.home() / "Downloads"),
        sdk_cache_dir=_env_path("AEM_SDK_CACHE_DIR", cache_dir / "aem-sdk"),
        browser_profile_dir=browser_profile_dir,
        playwright_browsers_dir=_env_path(
            "AEM_PLAYWRIGHT_BROWSERS_DIR", browser_profile_dir.parent / "playwright-browsers"
        ),
        download_timeout_seconds=max(_env_int("AEM_DOWNLOAD_TIMEOUT", 300), 30),
        page_load_timeout_seconds=max(_env_int("AEM_PAGE_LOAD_TIMEOUT", 600), 10),
        maven_repository_url=os.environ.get("AEM_MAVEN_REPOSITORY_URL", DEFAULT_MAVEN_REPOSITORY_URL),
        oak_upgrade_cache_dir=_env_path("AEM_OAK_UPGRADE_CACHE_DIR", cache_dir / "oak-upgrade"),
        oak_upgrade_version=os.environ.get("AEM_OAK_UPGRADE_VERSION", "").strip() or None,
        aem_port=_env_int("AEM_PORT", 4502),
        aem_debug_port=_env_int("AEM_DEBUG_PORT", 45022),
        aem_startup_timeout_seconds=max(_env_int("AEM_STARTUP_TIMEOUT", 600), 30),
        aem_shutdown_timeout_seconds=max(_env_int("AEM_SHUTDOWN_TIMEOUT", 300), 10),
    )


def migrate_legacy_files(config: Config) -> None:
    """Copy ``instances.json``/``state.json`` from the old location to the data dir.

    Older versions stored these files in the current working directory, which
    is unpredictable for a double-clicked executable. The originals are kept.
    """
    legacy_dirs = {Path.cwd().resolve()}
    if is_frozen():
        legacy_dirs.add(executable_dir())

    for target in (config.instances_file, config.state_file):
        if target.exists() or target.parent != config.data_dir:
            continue
        for directory in legacy_dirs:
            candidate = directory / target.name
            if not candidate.is_file() or candidate.resolve() == target.resolve():
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate, target)
                logger.info("Migrated %s to %s", candidate, target)
            except OSError as exc:
                logger.warning("Could not migrate %s: %s", candidate, exc)
            break


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value).expanduser().resolve() if value else default


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        raise ValueError(f"Environment variable {name} must be an integer, got {value!r}") from None
