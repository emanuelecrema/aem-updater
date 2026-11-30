"""AEM SDK cache and authenticated download from Adobe Software Distribution."""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
import zipfile
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from aem_updater.core.version import AemVersion
from aem_updater.services.playwright_env import PlaywrightEnvironment

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]

QUICKSTART_JAR_NAME = "aem-sdk-quickstart.jar"
PARTIAL_SUFFIX = ".part"
DOWNLOADS_HOST = "https://downloads.experiencecloud.adobe.com"
_CHUNK_SIZE = 256 * 1024
_PROGRESS_INTERVAL_SECONDS = 0.2
# Example: aem-sdk-2026.3.25194.20260330T181734Z-260300.zip
_MAIN_ARCHIVE_RE = re.compile(r"^aem-sdk-\d{4}\.\d+\.\d+\..+\.zip$")


def is_main_sdk_archive(file_name: str) -> bool:
    return _MAIN_ARCHIVE_RE.match(file_name.lower()) is not None


class SdkCache:
    """Folder holding the downloaded SDK archive and its extracted content."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir

    @property
    def directory(self) -> Path:
        return self._cache_dir

    def clear(self) -> None:
        if self._cache_dir.exists():
            shutil.rmtree(self._cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        logger.info("Cleared SDK cache: %s", self._cache_dir)

    def find_jar(self, version: AemVersion) -> Path | None:
        """Quickstart jar for ``version`` from a previously downloaded artifact."""
        if not self._cache_dir.is_dir():
            return None
        token = str(version).lower()
        candidates = [
            path
            for path in self._cache_dir.iterdir()
            if path.is_file() and token in path.name.lower() and path.suffix.lower() in {".jar", ".zip"}
        ]
        # Prefer the full SDK archive, then the most recent file.
        candidates.sort(key=lambda p: (p.suffix.lower() == ".zip", p.stat().st_mtime), reverse=True)
        for artifact in candidates:
            jar = self.materialize(artifact, version)
            logger.info("Reusing cached SDK: %s", jar)
            return jar
        return None

    def materialize(self, artifact: Path, version: AemVersion) -> Path:
        """Turn a downloaded artifact (zip or jar) into ``aem-sdk-quickstart.jar``."""
        package_dir = artifact.parent
        suffix = artifact.suffix.lower()
        if suffix == ".zip":
            _safe_extract_all(artifact, package_dir)
            logger.info("Extracted SDK package: %s", artifact)
            return _normalize_quickstart_jar(package_dir, version).resolve()
        if suffix == ".jar":
            normalized = package_dir / QUICKSTART_JAR_NAME
            if artifact.resolve() != normalized.resolve():
                shutil.copy2(artifact, normalized)
            return normalized.resolve()
        raise RuntimeError(f"Unsupported SDK artifact type: {artifact}")


def _safe_extract_all(archive_path: Path, destination: Path) -> None:
    destination = destination.resolve()
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        for member in archive.infolist():
            if not member.filename or member.is_dir():
                continue
            target_path = (destination / member.filename).resolve()
            if not target_path.is_relative_to(destination):
                raise RuntimeError(f"Unsafe path in archive: {member.filename}")
            target_path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, target_path.open("wb") as target:
                shutil.copyfileobj(source, target)


def _normalize_quickstart_jar(package_dir: Path, version: AemVersion) -> Path:
    token = str(version).lower()
    jars = sorted(package_dir.rglob("*.jar"), key=lambda p: p.stat().st_size, reverse=True)
    preferred = [jar for jar in jars if token in jar.name.lower()]
    for candidate in preferred or jars:
        name = candidate.name.lower()
        if "quickstart" in name or "aem-sdk" in name:
            normalized = package_dir / QUICKSTART_JAR_NAME
            if candidate.resolve() != normalized.resolve():
                if normalized.exists():
                    normalized.unlink()
                shutil.move(str(candidate), str(normalized))
            return normalized
    raise RuntimeError(f"Quickstart jar not found in package: {package_dir}")


class SdkDownloader:
    """Downloads the SDK through a real browser session (Adobe login required)."""

    def __init__(
        self,
        cache: SdkCache,
        playwright_env: PlaywrightEnvironment,
        software_distribution_url: str,
        downloads_dir: Path,
        browser_profile_dir: Path,
        download_timeout_seconds: int,
        page_load_timeout_seconds: int,
    ) -> None:
        self._cache = cache
        self._playwright_env = playwright_env
        self._software_distribution_url = software_distribution_url
        self._downloads_dir = downloads_dir
        self._browser_profile_dir = browser_profile_dir
        self._download_timeout_seconds = download_timeout_seconds
        self._page_load_timeout_ms = page_load_timeout_seconds * 1000

    def download(self, version: AemVersion, progress: ProgressCallback | None = None) -> Path:
        """Open the Software Distribution portal, find the SDK row and download it.

        A visible browser window is used so the user can log in to Adobe; the
        session is kept in a persistent profile for the next runs.
        """
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError("Playwright is required to download the AEM SDK.") from exc

        for directory in (self._downloads_dir, self._cache.directory, self._browser_profile_dir):
            directory.mkdir(parents=True, exist_ok=True)

        with self._playwright_env.activated(), sync_playwright() as playwright:
            context = self._launch_browser(playwright)
            try:
                page = context.new_page()
                page.set_default_navigation_timeout(self._page_load_timeout_ms)
                download_url = self._resolve_download_url(page, version)
                session = _BrowserSession.capture(context, page, download_url)
            finally:
                # Close the window as soon as the URL is known, so the user is not
                # left looking at the portal while the download runs in the background.
                context.close()
            logger.info("Download URL resolved, browser closed")

            artifact = self._cache.directory / (Path(urlparse(download_url).path).name or f"aem-sdk-{version}.zip")
            if artifact.exists():
                logger.info("SDK already in cache: %s", artifact)
            else:
                self._download_to(playwright, session, download_url, artifact, progress)
        jar = self._cache.materialize(artifact, version)
        logger.info("SDK ready: %s", jar)
        return jar

    def _launch_browser(self, playwright):
        try:
            return playwright.chromium.launch_persistent_context(
                user_data_dir=str(self._browser_profile_dir),
                headless=False,
                accept_downloads=True,
                downloads_path=str(self._downloads_dir),
            )
        except Exception as exc:
            message = str(exc)
            if "Executable doesn't exist" in message or "playwright install" in message.lower():
                raise RuntimeError(
                    "Playwright Chromium browser is missing. "
                    f"Expected executable: {playwright.chromium.executable_path}. "
                    f"Browsers folder: {self._playwright_env.browsers_dir}"
                ) from exc
            raise

    def _resolve_download_url(self, page, version: AemVersion) -> str:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

        expected_prefix = f"AEM SDK v{version}."
        logger.info("Opening %s", self._software_distribution_url)
        page.goto(self._software_distribution_url, wait_until="domcontentloaded")

        # The downloads table lives inside an iframe: scope all locators to it.
        frame = page.frame_locator("iframe[title='Main Content']")
        logger.info("Looking for SDK row: %s (log in to Adobe if requested)", expected_prefix)
        row = frame.locator("tr.spectrum-Table-row", has_text=expected_prefix).first
        try:
            row.wait_for(state="visible", timeout=self._page_load_timeout_ms)
        except PlaywrightTimeoutError as exc:
            debug_html = self._downloads_dir / "aem-updater-debug-page.html"
            debug_html.write_text(page.content(), encoding="utf-8")
            raise RuntimeError(
                f"Could not find the SDK row '{expected_prefix}' at {page.url}. "
                f"Log in and check the downloads table. Page saved to: {debug_html}"
            ) from exc

        row.click()
        dialog = frame.locator("[role='alertdialog']").first
        dialog.wait_for(state="visible", timeout=self._page_load_timeout_ms)

        eula_checkbox = dialog.locator("#checkbox-AcceptEULA")
        eula_checkbox.wait_for(state="visible", timeout=self._page_load_timeout_ms)
        if not eula_checkbox.is_checked():
            eula_checkbox.check()
            logger.info("EULA accepted")

        download_button = dialog.locator("button:has-text('Download'), a:has-text('Download')").first
        download_button.wait_for(state="visible", timeout=self._page_load_timeout_ms)

        href = download_button.get_attribute("href")
        if not href:
            link = dialog.locator("a[href]").first
            if link.count() > 0:
                href = link.get_attribute("href")
        if not href:
            href = row.get_attribute("data-asset-share-asset")
        if not href:
            raise RuntimeError("Could not resolve the SDK download URL from the download dialog.")

        if href.startswith("http"):
            return href
        return f"{DOWNLOADS_HOST}/{href.lstrip('/')}"

    def _download_to(self, playwright, session: _BrowserSession, url: str, target: Path, progress) -> None:
        """Download to ``<target>.part`` and rename on success, so the cache never
        contains a truncated artifact."""
        partial = target.with_name(target.name + PARTIAL_SUFFIX)
        logger.info("Downloading %s", url)
        try:
            self._stream_download(session, url, partial, progress)
        except Exception as exc:
            logger.warning("Streaming download failed (%s); retrying with the browser session", exc)
            request_context = playwright.request.new_context(
                storage_state=session.storage_state,
                user_agent=session.user_agent,
            )
            try:
                response = request_context.get(url, timeout=self._download_timeout_seconds * 1000)
                if not response.ok:
                    partial.unlink(missing_ok=True)
                    raise RuntimeError(f"Download failed with HTTP status {response.status}.") from exc
                partial.write_bytes(response.body())
            finally:
                request_context.dispose()
        os.replace(partial, target)
        logger.info("Downloaded %s (%.1f MB)", target.name, target.stat().st_size / 1024 / 1024)

    def _stream_download(self, session: _BrowserSession, url: str, out_path: Path, progress) -> None:
        """Plain HTTP download that reuses the browser cookies, reporting progress."""
        headers = {}
        if session.cookie_header:
            headers["Cookie"] = session.cookie_header
        if session.user_agent:
            headers["User-Agent"] = session.user_agent

        request = Request(url, headers=headers, method="GET")
        with urlopen(request, timeout=self._download_timeout_seconds) as response:
            total = int(response.headers.get("Content-Length") or 0)
            downloaded = 0
            last_report = 0.0
            with out_path.open("wb") as target:
                while chunk := response.read(_CHUNK_SIZE):
                    target.write(chunk)
                    downloaded += len(chunk)
                    now = time.monotonic()
                    if progress and now - last_report >= _PROGRESS_INTERVAL_SECONDS:
                        progress(downloaded, total)
                        last_report = now
            if progress:
                progress(downloaded, total or downloaded)
        if total and downloaded < total:
            raise RuntimeError(f"Download incomplete: {downloaded} of {total} bytes.")


class _BrowserSession:
    """Authentication state copied from the browser before it is closed."""

    def __init__(self, cookie_header: str, user_agent: str | None, storage_state: dict) -> None:
        self.cookie_header = cookie_header
        self.user_agent = user_agent
        self.storage_state = storage_state

    @classmethod
    def capture(cls, context, page, url: str) -> _BrowserSession:
        cookie_header = "; ".join(
            f"{cookie['name']}={cookie['value']}"
            for cookie in context.cookies(url)
            if cookie.get("name") and cookie.get("value")
        )
        try:
            user_agent = page.evaluate("() => navigator.userAgent")
        except Exception:
            user_agent = None
        return cls(cookie_header, user_agent, context.storage_state())
