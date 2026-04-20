from dataclasses import dataclass

from config import load_config
from services.http_client import HttpClient
from services.adobe_release_service import AdobeReleaseService
from services.local_instance_service import LocalInstanceService
from services.parser_service import ReleaseParser
from services.updater_service import UpdaterService
from storage.file_state_repository import FileStateRepository
from storage.instances_config_repository import InstancesConfigRepository
from utils.logging_utils import build_logger

@dataclass
class AppContext:
    config: object
    logger: object
    http_client: HttpClient
    release_parser: ReleaseParser
    state_repository: FileStateRepository
    release_service: AdobeReleaseService
    instances_config_repository: InstancesConfigRepository
    local_instance_service: LocalInstanceService
    updater_service: UpdaterService

def build_app_context() -> AppContext:
    config = load_config()
    logger = build_logger(config.log_level, config.log_file_path)

    http_client = HttpClient(
        timeout=config.http_timeout_seconds,
        user_agent=config.user_agent,
    )

    release_parser = ReleaseParser()

    state_repository = FileStateRepository(
        file_path=config.state_file_path
    )

    release_service = AdobeReleaseService(
        http_client=http_client,
        parser=release_parser,
        state_repository=state_repository,
        release_notes_url=config.release_notes_url,
        maintenance_release_notes_url=config.maintenance_release_notes_url,
    )

    instances_config_repository = InstancesConfigRepository(
        file_path=config.instances_file_path
    )

    local_instance_service = LocalInstanceService()
    updater_service = UpdaterService(
        software_distribution_url=config.software_distribution_url,
        downloads_dir=config.downloads_dir,
        browser_profile_dir=config.browser_profile_dir,
        aem_sdk_cache_dir=config.aem_sdk_cache_dir,
        download_timeout_seconds=config.download_timeout_seconds,
        page_load_timeout_seconds=config.page_load_timeout_seconds,
    )

    return AppContext(
        config=config,
        logger=logger,
        http_client=http_client,
        release_parser=release_parser,
        state_repository=state_repository,
        release_service=release_service,
        instances_config_repository=instances_config_repository,
        local_instance_service=local_instance_service,
        updater_service=updater_service,
    )