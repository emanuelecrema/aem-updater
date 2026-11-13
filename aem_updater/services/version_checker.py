"""Refreshes the "latest verified" AEM version stored in the application state."""

from __future__ import annotations

import logging

from aem_updater.core.version import AemVersion
from aem_updater.services.release_service import AdobeReleaseService
from aem_updater.services.sdk_service import SdkCache
from aem_updater.storage.state_repository import StateRepository

logger = logging.getLogger(__name__)


class VersionChecker:
    def __init__(
        self,
        release_service: AdobeReleaseService,
        state_repository: StateRepository,
        sdk_cache: SdkCache,
    ) -> None:
        self._release_service = release_service
        self._state = state_repository
        self._sdk_cache = sdk_cache

    def check(self) -> AemVersion:
        """Fetch the latest release; when it changed, drop the obsolete cached SDK."""
        latest = self._release_service.fetch_latest_version()
        previous = self._state.get_latest_verified()
        if previous is not None and previous != latest:
            logger.info("New AEM release %s (previous: %s); clearing SDK cache", latest, previous)
            self._sdk_cache.clear()
            self._state.clear_cached_sdk_version()
        self._state.set_latest_verified(latest)
        return latest
