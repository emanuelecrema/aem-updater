import shutil
import sys
import subprocess
import os
import signal
import socket
import time
import zipfile
import re
from pathlib import Path
from typing import Callable, Optional
import logging
import base64
from http.cookiejar import CookieJar
from urllib.parse import urlparse
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen
from urllib.error import HTTPError, URLError

from models.instance import AemInstance

logger = logging.getLogger("aem-updater")


class UpdaterService:
    def __init__(
        self,
        software_distribution_url: str,
        downloads_dir: str,
        browser_profile_dir: str,
        aem_sdk_cache_dir: str,
        download_timeout_seconds: int,
        page_load_timeout_seconds: int = 60,
    ) -> None:
        self._software_distribution_url = software_distribution_url
        self._is_windows = os.name == "nt"
        self._downloads_dir = Path(downloads_dir).expanduser().resolve()
        self._cache_dir = Path(aem_sdk_cache_dir).expanduser().resolve()
        self._browser_profile_dir = Path(browser_profile_dir).expanduser().resolve()
        self._playwright_browsers_dir = self._browser_profile_dir.parent / "playwright-browsers"
        self._download_timeout_ms = max(download_timeout_seconds, 30) * 1000
        self._page_load_timeout_ms = max(page_load_timeout_seconds, 10) * 1000

    def build_playwright_env(self, base_env: Optional[dict[str, str]] = None) -> dict[str, str]:
        env = (base_env or os.environ).copy()
        self._playwright_browsers_dir.mkdir(parents=True, exist_ok=True)
        env["PLAYWRIGHT_BROWSERS_PATH"] = str(self._playwright_browsers_dir)
        return env

    def with_playwright_env(self) -> tuple[dict[str, Optional[str]], dict[str, str]]:
        """
        Apply Playwright environment overrides to process env and return
        (previous_values, applied_values) so caller can restore safely.
        """
        applied = self.build_playwright_env()
        previous = {
            "PLAYWRIGHT_BROWSERS_PATH": os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
        }
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = applied["PLAYWRIGHT_BROWSERS_PATH"]
        return previous, applied

    @staticmethod
    def restore_playwright_env(previous: dict[str, Optional[str]]) -> None:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    @property
    def software_distribution_url(self) -> str:
        return self._software_distribution_url

    def clear_sdk_cache(self) -> None:
        if self._cache_dir.exists():
            shutil.rmtree(self._cache_dir)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        logger.info("🧹 Cleared SDK cache directory: %s", self._cache_dir)

    def _print_download_progress(
        self,
        downloaded: int,
        total: int,
    ) -> None:
        if total <= 0:
            return

        ratio = min(max(downloaded / total, 0.0), 1.0)
        width = 30
        filled = int(width * ratio)
        bar = "#" * filled + "-" * (width - filled)
        percent = int(ratio * 100)
        downloaded_mb = downloaded / (1024 * 1024)
        total_mb = total / (1024 * 1024)
        print(
            f"\rDownloading SDK [{bar}] {percent:3d}% "
            f"({downloaded_mb:.1f}/{total_mb:.1f} MB)",
            end="",
            flush=True,
        )

    def _download_with_progress(
        self,
        context,
        page,
        download_url: str,
        out_path: Path,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        cookies = context.cookies(download_url)
        cookie_header = "; ".join(
            f"{cookie['name']}={cookie['value']}"
            for cookie in cookies
            if cookie.get("name") and cookie.get("value")
        )

        headers = {}
        if cookie_header:
            headers["Cookie"] = cookie_header

        try:
            user_agent = page.evaluate("() => navigator.userAgent")
            if user_agent:
                headers["User-Agent"] = user_agent
        except Exception:
            pass

        timeout_seconds = max(self._download_timeout_ms // 1000, 30)
        request = Request(download_url, headers=headers, method="GET")

        with urlopen(request, timeout=timeout_seconds) as response:
            status = getattr(response, "status", 200)
            if status >= 400:
                raise RuntimeError(f"Download request failed with status {status}.")

            total = int(response.headers.get("Content-Length") or 0)
            downloaded = 0
            chunk_size = 256 * 1024

            with out_path.open("wb") as target:
                while True:
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    target.write(chunk)
                    downloaded += len(chunk)
                    self._print_download_progress(downloaded, total)
                    if progress_callback:
                        progress_callback(downloaded, total)

            if total > 0:
                self._print_download_progress(total, total)
                if progress_callback:
                    progress_callback(total, total)
                print()
            else:
                if progress_callback:
                    progress_callback(downloaded, 0)
                print(f"Downloaded SDK ({downloaded / (1024 * 1024):.1f} MB)")

            sys.stdout.flush()

    def _safe_extract_all(self, archive_path: Path, destination: Path) -> None:
        destination.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive_path) as archive:
            for member in archive.infolist():
                member_name = member.filename
                if not member_name or member_name.endswith("/"):
                    continue

                target_path = (destination / member_name).resolve()
                if not str(target_path).startswith(str(destination.resolve())):
                    raise RuntimeError(f"Unsafe path in archive: {member_name}")

                target_path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, target_path.open("wb") as target:
                    shutil.copyfileobj(source, target)

    def _normalize_quickstart_jar(
        self,
        package_dir: Path,
        feature_train: str,
        maintenance_number: int,
    ) -> Path:
        token = f"{feature_train}.{maintenance_number}".lower()
        quickstart_candidates = sorted(
            package_dir.rglob("*.jar"),
            key=lambda p: p.stat().st_size,
            reverse=True,
        )

        preferred_candidates = [
            candidate
            for candidate in quickstart_candidates
            if token in candidate.name.lower()
        ]
        search_candidates = preferred_candidates or quickstart_candidates

        for candidate in search_candidates:
            name = candidate.name.lower()
            if "quickstart" in name or "aem-sdk" in name:
                normalized = package_dir / "aem-sdk-quickstart.jar"
                if candidate.resolve() != normalized.resolve():
                    if normalized.exists():
                        normalized.unlink()
                    shutil.move(str(candidate), str(normalized))
                return normalized

        raise RuntimeError(f"Quickstart jar not found in package: {package_dir}")

    def _materialize_sdk_package(
        self,
        artifact_path: Path,
        feature_train: str,
        maintenance_number: int,
    ) -> Path:
        package_dir = artifact_path.parent

        suffix = artifact_path.suffix.lower()
        if suffix == ".zip":
            self._safe_extract_all(artifact_path, package_dir)
            logger.info("📦 Extracted SDK package: %s", artifact_path)
            return self._normalize_quickstart_jar(
                package_dir,
                feature_train,
                maintenance_number,
            )

        if suffix == ".jar":
            normalized = package_dir / "aem-sdk-quickstart.jar"
            if artifact_path.resolve() != normalized.resolve():
                shutil.copy2(artifact_path, normalized)
            return normalized

        raise RuntimeError(f"Unsupported SDK artifact type: {artifact_path}")

    def _is_main_bundle_archive(self, file_name: str) -> bool:
        # Example: aem-sdk-2026.3.25194.20260330T181734Z-260300.zip
        return re.match(r"^aem-sdk-\d{4}\.\d+\.\d+\..+\.zip$", file_name.lower()) is not None

    def get_cached_sdk_jar(
        self,
        feature_train: str,
        maintenance_number: int,
    ) -> Optional[Path]:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._downloads_dir.mkdir(parents=True, exist_ok=True)

        token = f"{feature_train}.{maintenance_number}".lower()
        candidates = sorted(
            self._cache_dir.glob("*"),
            key=lambda path: (
                1 if path.suffix.lower() == ".zip" else 0,
                path.stat().st_mtime,
            ),
            reverse=True,
        )

        for cache_path in candidates:
            if not cache_path.is_file():
                continue
            if token not in cache_path.name.lower():
                continue

            if cache_path.suffix.lower() not in {".jar", ".zip"}:
                continue

            jar_path = self._materialize_sdk_package(
                cache_path,
                feature_train,
                maintenance_number,
            )

            logger.info("♻️ Reusing cached SDK jar: %s", jar_path)
            return jar_path.resolve()

        return None

    def download_sdk_jar(
        self,
        feature_train: str,
        maintenance_number: int,
        progress_callback: Optional[Callable[[int, int], None]] = None,
    ) -> Path:
        try:
            from playwright.sync_api import TimeoutError, sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is required for automated authenticated download. "
                "Install dependencies and run: playwright install chromium"
            ) from exc

        expected_prefix = f"AEM SDK v{feature_train}.{maintenance_number}."
        self._downloads_dir.mkdir(parents=True, exist_ok=True)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._browser_profile_dir.mkdir(parents=True, exist_ok=True)

        previous_env, _ = self.with_playwright_env()
        try:
            with sync_playwright() as playwright:
                try:
                    context = playwright.chromium.launch_persistent_context(
                        user_data_dir=str(self._browser_profile_dir),
                        headless=False,
                        accept_downloads=True,
                        downloads_path=str(self._downloads_dir),
                    )
                except Exception as exc:
                    message = str(exc)
                    if "Executable doesn't exist" in message or "playwright install" in message.lower():
                        executable_path = Path(playwright.chromium.executable_path)
                        raise RuntimeError(
                            "Playwright Chromium browser is missing. "
                            "Run: python -m playwright install chromium. "
                            f"Expected executable: {executable_path}. "
                            f"PLAYWRIGHT_BROWSERS_PATH: {self._playwright_browsers_dir}"
                        ) from exc
                    raise
                try:
                    page = context.new_page()
                    logger.info(f"🌐 Navigating to {self._software_distribution_url}")
                    page.goto(self._software_distribution_url, wait_until="domcontentloaded")
                    logger.info("⏳ Waiting for content iframe...")

                    # The downloads table lives inside an iframe - scope all locators to it
                    frame = page.frame_locator("iframe[title='Main Content']")

                    logger.info(f"🔍 Looking for SDK row: {expected_prefix}")
                    row = frame.locator("tr.spectrum-Table-row", has_text=expected_prefix).first

                    try:
                        row.wait_for(state="visible", timeout=self._page_load_timeout_ms)
                        logger.info("✅ Row found!")
                    except TimeoutError as exc:
                        html_content = page.content()
                        logger.error(f"❌ Row not found. URL: {page.url}")
                        debug_html = self._downloads_dir / "debug_page.html"
                        debug_html.write_text(html_content, encoding="utf-8")
                        logger.error(f"HTML snapshot saved to: {debug_html}")
                        raise RuntimeError(
                            f"Could not find SDK row for '{expected_prefix}'. "
                            f"Log in and verify the table. HTML saved to: {debug_html}"
                        ) from exc

                    # Click the row to open the detail dialog
                    row.click()
                    logger.info("↗️ Row clicked, waiting for detail dialog...")

                    dialog = frame.locator("[role='alertdialog']").first
                    dialog.wait_for(state="visible", timeout=self._page_load_timeout_ms)

                    eula_checkbox = dialog.locator("#checkbox-AcceptEULA")
                    eula_checkbox.wait_for(state="visible", timeout=self._page_load_timeout_ms)
                    if not eula_checkbox.is_checked():
                        eula_checkbox.check()
                        logger.info("✅ EULA checkbox selected")

                    download_button = dialog.locator(
                        "button:has-text('Download'), a:has-text('Download')"
                    ).first
                    download_button.wait_for(state="visible", timeout=self._page_load_timeout_ms)

                    # Always download with an authenticated HTTP request made by the program,
                    # not by the browser download manager.
                    href = download_button.get_attribute("href")
                    if not href:
                        link_in_dialog = dialog.locator("a[href]").first
                        if link_in_dialog.count() > 0:
                            href = link_in_dialog.get_attribute("href")

                    if not href:
                        href = row.get_attribute("data-asset-share-asset")

                    if not href:
                        raise RuntimeError(
                            "Could not resolve a download URL from dialog or row attributes."
                        )

                    if href.startswith("http"):
                        download_url = href
                    elif href.startswith("/"):
                        download_url = "https://downloads.experiencecloud.adobe.com" + href
                    else:
                        download_url = "https://downloads.experiencecloud.adobe.com/" + href

                    logger.info(f"🔗 Downloading via HTTP request: {download_url}")
                    parsed_path = urlparse(download_url).path
                    filename = Path(parsed_path).name or f"aem-sdk-{feature_train}.{maintenance_number}.jar"
                    cache_path = self._cache_dir / filename

                    if cache_path.exists():
                        jar_path = self._materialize_sdk_package(
                            cache_path,
                            feature_train,
                            maintenance_number,
                        )
                        logger.info(f"♻️ Using cached SDK: {jar_path}")
                        return jar_path.resolve()

                    try:
                        self._download_with_progress(
                            context,
                            page,
                            download_url,
                            cache_path,
                            progress_callback=progress_callback,
                        )
                    except Exception as exc:
                        logger.warning(
                            "Progressive download failed (%s), falling back to Playwright request.",
                            exc,
                        )
                        response = context.request.get(download_url, timeout=self._download_timeout_ms)
                        if not response.ok:
                            raise RuntimeError(
                                f"Download request failed with status {response.status}."
                            )
                        cache_path.write_bytes(response.body())

                    jar_path = self._materialize_sdk_package(
                        cache_path,
                        feature_train,
                        maintenance_number,
                    )

                    logger.info(f"✅ Downloaded: {jar_path}")
                    return jar_path.resolve()
                finally:
                    context.close()
        finally:
            self.restore_playwright_env(previous_env)

    def prepare_instance_update(self, instance: AemInstance, source_jar: Path) -> Path:
        source_path = source_jar.expanduser().resolve()
        if not source_path.exists():
            raise FileNotFoundError(f"SDK jar not found: {source_path}")

        instance_dir = instance.instance_dir()
        target_dir = instance_dir.parent / f"{instance_dir.name}-new"
        target_dir.mkdir(parents=True, exist_ok=True)

        source_dir = source_path.parent
        for entry in source_dir.iterdir():
            if entry.is_file() and self._is_main_bundle_archive(entry.name):
                continue
            destination = target_dir / entry.name
            if entry.is_dir():
                shutil.copytree(entry, destination, dirs_exist_ok=True)
            else:
                shutil.copy2(entry, destination)

        target_jar = target_dir / source_path.name
        if not target_jar.exists():
            quickstart_candidate = target_dir / "aem-sdk-quickstart.jar"
            if quickstart_candidate.exists():
                target_jar = quickstart_candidate
            elif source_path.exists():
                shutil.copy2(source_path, target_jar)
            else:
                raise FileNotFoundError(
                    f"Prepared SDK jar not found in package: {source_dir}"
                )
        return target_jar

    def swap_instance_folders(self, instance: AemInstance, new_dir: Path) -> Path:
        """Rename [instance] -> [instance]_backup_[timestamp] and [instance]-new -> [instance].

        Returns the path of the backup folder.
        """
        import datetime

        instance_dir = instance.instance_dir()
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = instance_dir.parent / f"{instance_dir.name}_backup_{timestamp}"

        instance_dir.rename(backup_path)
        logger.info("📦 Renamed original instance: %s -> %s", instance_dir, backup_path)

        new_dir.rename(instance_dir)
        logger.info("✅ Renamed new instance: %s -> %s", new_dir, instance_dir)

        return backup_path

    def start_prepared_instance(
        self,
        target_jar: Path,
        status_callback: Optional[Callable[[str, str], None]] = None,
    ) -> int:
        jar_path = target_jar.expanduser().resolve()
        if not jar_path.exists():
            raise FileNotFoundError(f"Prepared SDK jar not found: {jar_path}")

        self._ensure_port_available(4502)

        working_dir = jar_path.parent
        command = [
            "java",
            "-Xmx2048m",
            "-Xdebug",
            "-XX:+UseParallelGC",
            "--add-opens=java.desktop/com.sun.imageio.plugins.jpeg=ALL-UNNAMED",
            "--add-opens=java.base/sun.net.www.protocol.jrt=ALL-UNNAMED",
            "--add-opens=java.naming/javax.naming.spi=ALL-UNNAMED",
            "--add-opens=java.xml/com.sun.org.apache.xerces.internal.dom=ALL-UNNAMED",
            "--add-opens=java.base/java.lang=ALL-UNNAMED",
            "--add-opens=java.base/jdk.internal.loader=ALL-UNNAMED",
            "--add-opens=java.base/java.net=ALL-UNNAMED",
            "-Dnashorn.args=--no-deprecation-warning",
            "-Xrunjdwp:server=y,transport=dt_socket,address=*:45022,suspend=n",
            "-jar",
            jar_path.name,
            "-gui",
            "-nofork",
            "-p",
            "4502",
            "-r",
            "author,local",
        ]

        process = subprocess.Popen(
            command,
            cwd=str(working_dir),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if self._is_windows else 0,
            start_new_session=not self._is_windows,
        )
        start_message = f"Started AEM instance from {working_dir} (PID {process.pid})"
        logger.info("🚀 %s", start_message)
        self._emit_status(status_callback, "INFO", start_message)
        return process.pid

    def _is_port_open(self, host: str, port: int, timeout: int = 1) -> bool:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    def _is_aem_http_ready(self, host: str, port: int, timeout: int = 2) -> bool:
        service_url = f"http://{host}:{port}/crx/packmgr/service.jsp"
        login_url = f"http://{host}:{port}/j_security_check"
        success_marker = '<status code="200">ok</status>'

        def has_ready_marker(payload: str) -> bool:
            return success_marker in payload

        def read_body(response) -> str:
            return response.read().decode("utf-8", errors="ignore")

        # 1) Direct check in case endpoint is already authenticated.
        try:
            with urlopen(Request(service_url, method="GET"), timeout=timeout) as response:
                if response.status < 500 and has_ready_marker(read_body(response)):
                    return True
        except HTTPError as exc:
            if exc.code >= 500:
                return False
        except URLError:
            return False

        # 2) Try HTTP Basic auth with admin/admin.
        token = base64.b64encode(b"admin:admin").decode("ascii")
        basic_request = Request(
            service_url,
            method="GET",
            headers={"Authorization": f"Basic {token}"},
        )
        try:
            with urlopen(basic_request, timeout=timeout) as response:
                if response.status < 500 and has_ready_marker(read_body(response)):
                    return True
        except HTTPError as exc:
            if exc.code >= 500:
                return False
        except URLError:
            return False

        # 3) Fallback: simulate login page flow and retry endpoint.
        try:
            opener = build_opener(HTTPCookieProcessor(CookieJar()))

            with opener.open(Request(service_url, method="GET"), timeout=timeout) as response:
                _ = read_body(response)

            login_payload = "j_username=admin&j_password=admin&j_validate=true".encode("utf-8")
            login_request = Request(
                login_url,
                data=login_payload,
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            opener.open(login_request, timeout=timeout).read()

            with opener.open(Request(service_url, method="GET"), timeout=timeout) as response:
                body = read_body(response)
                return response.status < 500 and has_ready_marker(body)
        except (HTTPError, URLError):
            return False

    def _find_pids_on_port(self, port: int) -> list[int]:
        if self._is_windows:
            try:
                result = subprocess.run(
                    ["netstat", "-ano", "-p", "tcp"],
                    check=False,
                    capture_output=True,
                    text=True,
                )
                pids = set()
                suffix = f":{port}"
                for line in result.stdout.splitlines():
                    parts = line.strip().split()
                    if len(parts) < 5:
                        continue
                    protocol = parts[0].upper()
                    local_address = parts[1]
                    pid_token = parts[-1]

                    if protocol != "TCP":
                        continue
                    if not local_address.endswith(suffix):
                        continue
                    if pid_token.isdigit():
                        pids.add(int(pid_token))
                return sorted(pids)
            except FileNotFoundError:
                return []

        try:
            result = subprocess.run(
                ["lsof", "-ti", f"tcp:{port}"],
                check=False,
                capture_output=True,
                text=True,
            )
            output = result.stdout.strip()
            if output:
                return [int(line.strip()) for line in output.splitlines() if line.strip().isdigit()]
        except FileNotFoundError:
            pass

        try:
            result = subprocess.run(
                ["fuser", f"{port}/tcp"],
                check=False,
                capture_output=True,
                text=True,
            )
            output = (result.stdout or "") + " " + (result.stderr or "")
            pids = []
            for token in output.replace("\n", " ").split():
                if token.isdigit():
                    pids.append(int(token))
            return pids
        except FileNotFoundError:
            return []

    def _is_process_alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _terminate_pid(self, pid: int, force: bool = False) -> None:
        if pid <= 0:
            return

        if self._is_windows:
            command = ["taskkill", "/PID", str(pid), "/T"]
            if force:
                command.append("/F")
            try:
                subprocess.run(
                    command,
                    check=False,
                    capture_output=True,
                    text=True,
                )
            except FileNotFoundError:
                pass
            return

        signal_to_send = signal.SIGKILL if force else signal.SIGTERM
        try:
            os.killpg(pid, signal_to_send)
        except Exception:
            try:
                os.kill(pid, signal_to_send)
            except ProcessLookupError:
                return

    @staticmethod
    def _emit_status(
        status_callback: Optional[Callable[[str, str], None]],
        level: str,
        message: str,
    ) -> None:
        if status_callback is not None:
            status_callback(level, message)

    def _ensure_port_available(self, port: int, timeout_seconds: int = 30) -> None:
        if not self._is_port_open("127.0.0.1", port):
            return

        logger.warning("⚠️ Port %s is already in use. Stopping existing process...", port)
        pids = self._find_pids_on_port(port)
        for pid in pids:
            self._terminate_pid(pid)

        deadline = time.time() + max(timeout_seconds, 1)
        while time.time() < deadline:
            if not self._is_port_open("127.0.0.1", port):
                logger.info("✅ Port %s is now free", port)
                return
            time.sleep(1)

        raise RuntimeError(
            f"Port {port} is still in use after attempting to stop running AEM."
        )

    def stop_prepared_instance(
        self,
        pid: int,
        port: int = 4502,
        timeout_seconds: int = 300,
        status_callback: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        # Send termination to the launcher process (and process group on POSIX).
        # AEM Quickstart may spawn a child JVM with a different PGID, so we
        # also rely on port polling to detect full shutdown rather than PID
        # liveness, which only reflects the launcher process.
        if not self._is_process_alive(pid):
            launcher_exited_message = (
                f"AEM launcher process already exited (PID {pid}); checking port {port}."
            )
            logger.info(launcher_exited_message)
            self._emit_status(status_callback, "INFO", launcher_exited_message)
            if not self._is_port_open("127.0.0.1", port):
                stopped_message = f"AEM instance stopped (port {port} closed)"
                logger.info("✅ %s", stopped_message)
                self._emit_status(status_callback, "INFO", stopped_message)
                return
        else:
            self._terminate_pid(pid, force=False)

        stopping_message = (
            f"Sent termination signal to AEM instance (PID {pid}), waiting for port {port} to close..."
        )
        logger.info("🛑 %s", stopping_message)
        self._emit_status(status_callback, "INFO", stopping_message)

        deadline = time.time() + max(timeout_seconds, 1)
        while time.time() < deadline:
            if not self._is_port_open("127.0.0.1", port):
                stopped_message = f"AEM instance stopped (port {port} closed)"
                logger.info("✅ %s", stopped_message)
                self._emit_status(status_callback, "INFO", stopped_message)
                return
            time.sleep(2)

        force_kill_message = (
            f"AEM instance did not release port {port} within {timeout_seconds} s, forcing kill."
        )
        logger.warning("⚠️ %s", force_kill_message)
        self._emit_status(status_callback, "WARNING", force_kill_message)
        # Kill any child processes still holding the port.
        for lingering_pid in self._find_pids_on_port(port):
            self._terminate_pid(lingering_pid, force=True)
        # Also force-kill the original launcher PID/group.
        self._terminate_pid(pid, force=True)

    def run_oak_upgrade(self, source_instance: AemInstance, target_dir: Path) -> None:
        external_libs = Path(__file__).parent.parent / "external-libs"
        jars = sorted(external_libs.glob("oak-upgrade-*.jar"))
        if not jars:
            raise FileNotFoundError(f"oak-upgrade jar not found in {external_libs}")
        oak_upgrade_jar = jars[-1]

        source_repo = source_instance.instance_dir() / "crx-quickstart" / "repository"
        dest_repo = target_dir.expanduser().resolve() / "crx-quickstart" / "repository"
        source_datastore = source_repo / "datastore"
        dest_datastore = dest_repo / "datastore"

        if not source_repo.exists():
            raise FileNotFoundError(f"Source repository not found: {source_repo}")
        if not source_datastore.exists():
            raise FileNotFoundError(f"Source datastore not found: {source_datastore}")
        dest_datastore.mkdir(parents=True, exist_ok=True)

        command = [
            "java",
            "-jar",
            str(oak_upgrade_jar),
            str(source_repo),
            str(dest_repo),
            "--copy-binaries",
            f"--src-datastore={source_datastore}",
            f"--datastore={dest_datastore}",
            "--copy-versions=true",
            "--copy-orphaned-versions=false",
            "--include-paths=/content",
        ]

        logger.info("🌳 Running oak-upgrade: %s → %s", source_repo, dest_repo)
        subprocess.run(command, check=True)
        logger.info("✅ oak-upgrade completed")

    def wait_prepared_instance_initialized(
        self,
        pid: int,
        host: str = "127.0.0.1",
        port: int = 4502,
        timeout_seconds: int = 600,
        poll_interval_seconds: int = 2,
        status_callback: Optional[Callable[[str, str], None]] = None,
    ) -> bool:
        deadline = time.time() + max(timeout_seconds, 1)
        consecutive_ready_checks = 0
        min_ready_checks = 3
        launcher_exited_logged = False

        while time.time() < deadline:
            # On Windows/frozen environments the launcher PID may exit while
            # the actual JVM continues in a child process. Do not fail early
            # on PID liveness; rely on network/http readiness.
            if not self._is_process_alive(pid) and not launcher_exited_logged:
                message = (
                    f"Launcher PID {pid} exited before readiness; continuing "
                    f"to wait for AEM on {host}:{port}."
                )
                logger.info(message)
                self._emit_status(status_callback, "INFO", message)
                launcher_exited_logged = True

            if self._is_port_open(host, port, timeout=2) and self._is_aem_http_ready(
                host, port, timeout=2
            ):
                consecutive_ready_checks += 1
                if consecutive_ready_checks >= min_ready_checks:
                    initialized_message = (
                        f"AEM instance initialized and listening on {host}:{port} (PID {pid})"
                    )
                    logger.info("✅ %s", initialized_message)
                    self._emit_status(status_callback, "INFO", initialized_message)
                    return True
            else:
                consecutive_ready_checks = 0

            time.sleep(max(poll_interval_seconds, 1))

        timeout_message = (
            f"AEM readiness check timed out after {timeout_seconds} s on {host}:{port} "
            f"(launcher PID {pid})."
        )
        logger.warning("⚠️ %s", timeout_message)
        self._emit_status(status_callback, "WARNING", timeout_message)
        return False
