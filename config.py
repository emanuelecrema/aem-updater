import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    release_notes_url: str
    maintenance_release_notes_url: str
    software_distribution_url: str
    downloads_dir: str
    browser_profile_dir: str
    download_timeout_seconds: int
    page_load_timeout_seconds: int
    state_file_path: str
    instances_file_path: str
    http_timeout_seconds: int
    user_agent: str
    log_level: str
    log_file_path: str
    aem_sdk_cache_dir: str


def _default_downloads_dir() -> str:
    return str(Path.home() / "Downloads")


def _default_cache_root_dir() -> str:
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            return os.path.join(local_app_data, "aem-updater")
        return str(Path.home() / "AppData" / "Local" / "aem-updater")

    return "~/.cache/aem-updater"


def load_config() -> Config:
    cache_root_dir = _default_cache_root_dir()

    return Config(
        release_notes_url=os.environ.get(
            "AEM_RELEASE_NOTES_URL",
            "https://experienceleague.adobe.com/en/docs/experience-manager-cloud-service"
            "/content/release-notes/release-notes/release-notes-current",
        ),
        maintenance_release_notes_url=os.environ.get(
            "AEM_MAINTENANCE_RELEASE_NOTES_URL",
            "https://experienceleague.adobe.com/en/docs/experience-manager-cloud-service"
            "/content/release-notes/maintenance/latest",
        ),
        software_distribution_url=os.environ.get(
            "AEM_SOFTWARE_DISTRIBUTION_URL",
            "https://experience.adobe.com/#/downloads/content/software-distribution/en/aemcloud.html",
        ),
        downloads_dir=os.environ.get("AEM_DOWNLOADS_DIR", _default_downloads_dir()),
        browser_profile_dir=os.environ.get(
            "AEM_BROWSER_PROFILE_DIR", os.path.join(cache_root_dir, "browser-profile")
        ),
        aem_sdk_cache_dir=os.environ.get(
            "AEM_SDK_CACHE_DIR", os.path.join(cache_root_dir, "aem-sdk")
        ),
        download_timeout_seconds=int(os.environ.get("AEM_DOWNLOAD_TIMEOUT", "300")),
        page_load_timeout_seconds=int(os.environ.get("AEM_PAGE_LOAD_TIMEOUT", "600")),
        state_file_path=os.environ.get("AEM_STATE_FILE", "state.json"),
        instances_file_path=os.environ.get("AEM_INSTANCES_FILE", "instances.json"),
        http_timeout_seconds=int(os.environ.get("AEM_HTTP_TIMEOUT", "30")),
        user_agent=os.environ.get(
            "AEM_USER_AGENT",
            "Mozilla/5.0 (compatible; aem-updater/1.0; +https://github.com/aem-updater)",
        ),
        log_level=os.environ.get("AEM_LOG_LEVEL", "INFO"),
        log_file_path=os.environ.get("AEM_LOG_FILE", "aem-updater.log"),
    )
