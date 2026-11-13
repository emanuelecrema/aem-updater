"""Discovery of the latest AEM as a Cloud Service release from Adobe's release notes."""

from __future__ import annotations

import logging
import re

from bs4 import BeautifulSoup

from aem_updater.core.version import AemVersion
from aem_updater.services.http_client import HttpClient

logger = logging.getLogger(__name__)

# Maintenance releases are announced as "Release NNNNN" (e.g. "Release 25194").
_MAINTENANCE_RE = re.compile(r"\bRelease\s+(\d{4,6})\b")


class ReleaseCheckError(RuntimeError):
    """The latest release could not be determined."""


def _page_text(html: str) -> str:
    return BeautifulSoup(html, "html.parser").get_text(separator=" ")


def parse_feature_release(html: str) -> AemVersion | None:
    """First ``YYYY.M.N`` version mentioned in the feature release notes (e.g. 2026.3.0)."""
    return AemVersion.parse(_page_text(html))


def parse_maintenance_number(html: str) -> int | None:
    """First maintenance release number in the maintenance release notes."""
    match = _MAINTENANCE_RE.search(_page_text(html))
    return int(match.group(1)) if match else None


class AdobeReleaseService:
    def __init__(
        self,
        http_client: HttpClient,
        release_notes_url: str,
        maintenance_release_notes_url: str,
    ) -> None:
        self._http_client = http_client
        self._release_notes_url = release_notes_url
        self._maintenance_release_notes_url = maintenance_release_notes_url

    def fetch_latest_version(self) -> AemVersion:
        """Combine the current feature train with the latest maintenance release."""
        feature = self._fetch_feature_release()
        maintenance = self._fetch_maintenance_number()
        latest = AemVersion(feature.year, feature.month, maintenance)
        logger.info("Latest AEM release: %s", latest)
        return latest

    def _fetch_feature_release(self) -> AemVersion:
        logger.info("Fetching release notes: %s", self._release_notes_url)
        version = parse_feature_release(self._http_client.get_text(self._release_notes_url))
        if version is None:
            raise ReleaseCheckError("feature release not found in the release notes")
        logger.info("Feature release found: %s", version)
        return version

    def _fetch_maintenance_number(self) -> int:
        url = self._maintenance_release_notes_url
        logger.info("Fetching maintenance release notes: %s", url)
        number = parse_maintenance_number(self._http_client.get_text(url))
        if number is None:
            raise ReleaseCheckError("maintenance release not found in the release notes")
        logger.info("Maintenance release found: %s", number)
        return number
