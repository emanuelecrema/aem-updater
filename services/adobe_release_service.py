import logging
import re
from dataclasses import dataclass
from typing import Optional

from models.release import Release
from services.http_client import HttpClient
from services.parser_service import ReleaseParser
from storage.file_state_repository import FileStateRepository

logger = logging.getLogger("aem-updater")


@dataclass
class UpdateCheckResult:
    latest_release: Optional[Release]
    is_new: bool


class AdobeReleaseService:
    def __init__(
        self,
        http_client: HttpClient,
        parser: ReleaseParser,
        state_repository: FileStateRepository,
        release_notes_url: str,
        maintenance_release_notes_url: str,
    ) -> None:
        self._http_client = http_client
        self._parser = parser
        self._state_repository = state_repository
        self._release_notes_url = release_notes_url
        self._maintenance_release_notes_url = maintenance_release_notes_url

    def get_latest_release(self) -> Optional[Release]:
        logger.info("Fetching release notes from: %s", self._release_notes_url)
        response = self._http_client.get(self._release_notes_url)
        release = self._parser.parse(response.text, self._release_notes_url)
        if release:
            logger.info("Version found: %s", release.version)
        else:
            logger.warning("No version found on the page.")
        return release

    def get_latest_maintenance_release(self) -> Optional[Release]:
        logger.info("Fetching maintenance release notes from: %s", self._maintenance_release_notes_url)
        response = self._http_client.get(self._maintenance_release_notes_url)
        release = self._parser.parse_maintenance(response.text, self._maintenance_release_notes_url)
        if release:
            logger.info("Maintenance version found: %s", release.version)
        else:
            logger.warning("No maintenance version found on the page.")
        return release

    def check_updates(self) -> UpdateCheckResult:
        latest = self.get_latest_release()
        if latest is None:
            return UpdateCheckResult(latest_release=None, is_new=False)

        latest_feature_train = self._extract_feature_train(latest.version)
        if latest_feature_train is None:
            logger.warning(
                "Could not extract feature train from version: %s", latest.version
            )
            return UpdateCheckResult(latest_release=latest, is_new=False)

        saved_compound = self._state_repository.load_version(
            key="latest_verified_aem_version"
        )
        saved_version = self._extract_feature_train(saved_compound or "")
        is_new = saved_version != latest_feature_train

        if is_new:
            logger.info(
                "New version detected: %s (previous: %s)",
                latest_feature_train,
                saved_version,
            )

        return UpdateCheckResult(latest_release=latest, is_new=is_new)

    def check_maintenance_updates(self) -> UpdateCheckResult:
        latest = self.get_latest_maintenance_release()
        if latest is None:
            return UpdateCheckResult(latest_release=None, is_new=False)

        saved_compound = self._state_repository.load_version(
            key="latest_verified_aem_version"
        )
        saved_version = self._extract_maintenance_number(saved_compound or "")
        is_new = saved_version != latest.version

        if is_new:
            logger.info(
                "New maintenance version detected: %s (previous: %s)",
                latest.version,
                saved_version,
            )

        return UpdateCheckResult(latest_release=latest, is_new=is_new)

    def _extract_feature_train(self, version: str) -> Optional[str]:
        match = re.search(r"\b(\d{4}\.\d+)\.\d+\b", version)
        if match:
            return match.group(1)
        return None

    def _extract_maintenance_number(self, version: str) -> Optional[str]:
        match = re.search(r"\b\d{4}\.\d+\.(\d+)\b", version)
        if match:
            return match.group(1)
        return None
