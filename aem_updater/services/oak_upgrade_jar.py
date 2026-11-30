"""oak-upgrade jar: downloaded from Maven Central and kept in a local cache.

On every use the latest released version is looked up in ``maven-metadata.xml``.
If it is not cached yet it is downloaded (checksum verified) and older cached
versions are deleted. Without network access the cached jar is used as is.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]
StatusCallback = Callable[[str], None]

GROUP_PATH = "org/apache/jackrabbit"
ARTIFACT_ID = "oak-upgrade"
PARTIAL_SUFFIX = ".part"
_CHUNK_SIZE = 256 * 1024
_JAR_RE = re.compile(rf"^{ARTIFACT_ID}-(?P<version>\d+(?:\.\d+)*)\.jar$")


class OakUpgradeJarError(RuntimeError):
    pass


def parse_version(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def latest_release_from_metadata(xml_text: str) -> str:
    """Latest non-snapshot version listed in a ``maven-metadata.xml``."""
    root = ET.fromstring(xml_text)
    versions = [(node.text or "").strip() for node in root.iterfind("./versioning/versions/version")]
    release = (root.findtext("./versioning/release") or "").strip()
    candidates = [v for v in [release, *versions] if re.fullmatch(r"\d+(?:\.\d+)*", v)]
    if not candidates:
        raise OakUpgradeJarError("No released version found in the Maven metadata.")
    return max(candidates, key=parse_version)


class OakUpgradeJarProvider:
    def __init__(
        self,
        cache_dir: Path,
        repository_url: str,
        timeout_seconds: int,
        user_agent: str,
        pinned_version: str | None = None,
    ) -> None:
        self._cache_dir = cache_dir
        self._base_url = f"{repository_url.rstrip('/')}/{GROUP_PATH}/{ARTIFACT_ID}"
        self._timeout = timeout_seconds
        self._user_agent = user_agent
        self._pinned_version = pinned_version

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    def cached_jars(self) -> list[tuple[str, Path]]:
        """Cached jars as ``(version, path)``, newest first."""
        if not self._cache_dir.is_dir():
            return []
        found = []
        for path in self._cache_dir.iterdir():
            match = _JAR_RE.match(path.name)
            if match and path.is_file():
                found.append((match["version"], path))
        return sorted(found, key=lambda item: parse_version(item[0]), reverse=True)

    def get_jar(
        self,
        progress: ProgressCallback | None = None,
        status: StatusCallback | None = None,
    ) -> Path:
        """Return the jar of the latest (or pinned) version, downloading it if needed."""
        status = status or (lambda _message: None)
        self._cache_dir.mkdir(parents=True, exist_ok=True)

        with requests.Session() as session:
            session.headers["User-Agent"] = self._user_agent
            try:
                version = self._pinned_version or self._fetch_latest_version(session)
            except (requests.RequestException, ET.ParseError, OakUpgradeJarError) as exc:
                cached = self.cached_jars()
                if not cached:
                    raise OakUpgradeJarError(
                        f"Could not check the latest oak-upgrade version ({exc}) and no jar is cached in "
                        f"{self._cache_dir}."
                    ) from exc
                logger.warning("Could not check the latest oak-upgrade version (%s); using the cached one", exc)
                status(f"Could not check for oak-upgrade updates, using cached {cached[0][1].name}")
                return cached[0][1]

            jar = self._cache_dir / f"{ARTIFACT_ID}-{version}.jar"
            if jar.is_file():
                logger.info("oak-upgrade %s already cached: %s", version, jar)
            else:
                status(f"Downloading oak-upgrade {version} from Maven Central...")
                self._download(session, version, jar, progress)
            self._remove_other_versions(keep=jar)
            return jar

    def _fetch_latest_version(self, session: requests.Session) -> str:
        response = session.get(f"{self._base_url}/maven-metadata.xml", timeout=self._timeout)
        response.raise_for_status()
        version = latest_release_from_metadata(response.text)
        logger.info("Latest oak-upgrade release: %s", version)
        return version

    def _download(self, session: requests.Session, version: str, target: Path, progress) -> None:
        url = f"{self._base_url}/{version}/{target.name}"
        expected_sha1 = self._fetch_sha1(session, url)
        partial = target.with_name(target.name + PARTIAL_SUFFIX)
        logger.info("Downloading %s", url)
        digest = hashlib.sha1()
        try:
            with session.get(url, stream=True, timeout=self._timeout) as response:
                response.raise_for_status()
                total = int(response.headers.get("Content-Length") or 0)
                downloaded = 0
                with partial.open("wb") as out:
                    for chunk in response.iter_content(_CHUNK_SIZE):
                        out.write(chunk)
                        digest.update(chunk)
                        downloaded += len(chunk)
                        if progress:
                            progress(downloaded, total)
            if total and downloaded < total:
                raise OakUpgradeJarError(f"Download incomplete: {downloaded} of {total} bytes.")
            if expected_sha1 and digest.hexdigest() != expected_sha1:
                raise OakUpgradeJarError(f"Checksum mismatch for {target.name}.")
            os.replace(partial, target)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
        logger.info("Downloaded %s (%.1f MB)", target.name, target.stat().st_size / 1024 / 1024)

    def _fetch_sha1(self, session: requests.Session, jar_url: str) -> str | None:
        try:
            response = session.get(f"{jar_url}.sha1", timeout=self._timeout)
            response.raise_for_status()
            return response.text.split()[0].strip().lower()
        except (requests.RequestException, IndexError) as exc:
            logger.warning("Could not get the checksum of %s (%s); skipping verification", jar_url, exc)
            return None

    def _remove_other_versions(self, keep: Path) -> None:
        for _version, path in self.cached_jars():
            if path != keep:
                try:
                    path.unlink()
                    logger.info("Removed old oak-upgrade jar: %s", path)
                except OSError as exc:
                    logger.warning("Could not remove %s: %s", path, exc)
        for partial in self._cache_dir.glob(f"{ARTIFACT_ID}-*.jar{PARTIAL_SUFFIX}"):
            partial.unlink(missing_ok=True)
