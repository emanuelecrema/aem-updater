"""Start, monitor and stop a local AEM quickstart process."""

from __future__ import annotations

import base64
import http.client
import logging
import subprocess
import time
from collections.abc import Callable
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener, urlopen

from aem_updater.services.process_utils import (
    IS_WINDOWS,
    LOCALHOST,
    find_java,
    find_listening_pids,
    is_port_open,
    terminate_process_tree,
)

logger = logging.getLogger(__name__)

StatusCallback = Callable[[str, str], None]
"""Receives ``(level, message)`` events, e.g. ``("INFO", "AEM started")``."""

LAUNCH_LOG_NAME = "aem-updater-launch.log"
_READY_MARKER = '<status code="200">ok</status>'
_REQUIRED_READY_CHECKS = 3
_EXITED_GRACE_SECONDS = 30

_JVM_OPTIONS = [
    "-Xmx2048m",
    "-XX:+UseParallelGC",
    "--add-opens=java.desktop/com.sun.imageio.plugins.jpeg=ALL-UNNAMED",
    "--add-opens=java.base/sun.net.www.protocol.jrt=ALL-UNNAMED",
    "--add-opens=java.naming/javax.naming.spi=ALL-UNNAMED",
    "--add-opens=java.xml/com.sun.org.apache.xerces.internal.dom=ALL-UNNAMED",
    "--add-opens=java.base/java.lang=ALL-UNNAMED",
    "--add-opens=java.base/jdk.internal.loader=ALL-UNNAMED",
    "--add-opens=java.base/java.net=ALL-UNNAMED",
    "-Dnashorn.args=--no-deprecation-warning",
]


def _noop_status(_level: str, _message: str) -> None:
    pass


class AemProcess:
    """A quickstart started with ``-nofork``: the JVM is the process we launched."""

    def __init__(self, process: subprocess.Popen, working_dir: Path, port: int) -> None:
        self._process = process
        self._working_dir = working_dir
        self._port = port

    @classmethod
    def start(
        cls,
        jar_path: Path,
        port: int,
        debug_port: int,
        status: StatusCallback = _noop_status,
    ) -> AemProcess:
        jar_path = jar_path.expanduser().resolve()
        if not jar_path.exists():
            raise FileNotFoundError(f"Quickstart jar not found: {jar_path}")

        working_dir = jar_path.parent
        command = [
            find_java(),
            *_JVM_OPTIONS,
            f"-agentlib:jdwp=transport=dt_socket,server=y,suspend=n,address=*:{debug_port}",
            "-jar",
            jar_path.name,
            "-gui",
            "-nofork",
            "-p",
            str(port),
            "-r",
            "author,local",
        ]
        # Keep the JVM output: it is the only clue when AEM fails to start
        # (wrong Java version, port conflicts, ...).
        with (working_dir / LAUNCH_LOG_NAME).open("ab") as launch_log:
            process = subprocess.Popen(
                command,
                cwd=str(working_dir),
                stdin=subprocess.DEVNULL,
                stdout=launch_log,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0,
                start_new_session=not IS_WINDOWS,
            )
        message = f"Started AEM from {working_dir} (PID {process.pid}, port {port})"
        logger.info(message)
        status("INFO", message)
        return cls(process, working_dir, port)

    @property
    def pid(self) -> int:
        return self._process.pid

    @property
    def launch_log(self) -> Path:
        return self._working_dir / LAUNCH_LOG_NAME

    def is_running(self) -> bool:
        return self._process.poll() is None

    def wait_until_ready(
        self,
        timeout_seconds: int,
        poll_interval_seconds: float = 2,
        status: StatusCallback = _noop_status,
    ) -> bool:
        """Wait until the package manager answers ``ok`` several times in a row."""
        deadline = time.monotonic() + timeout_seconds
        consecutive_ready = 0
        exited_at: float | None = None

        while time.monotonic() < deadline:
            if exited_at is None and not self.is_running():
                exited_at = time.monotonic()
                self._emit(
                    status,
                    "WARNING",
                    f"AEM process exited with code {self._process.returncode}; "
                    f"checking whether port {self._port} is still served...",
                )
            port_open = is_port_open(self._port, timeout=2)
            if exited_at is not None and not port_open:
                if time.monotonic() - exited_at > _EXITED_GRACE_SECONDS:
                    self._emit(
                        status,
                        "ERROR",
                        f"AEM stopped before becoming ready. See {self.launch_log}",
                    )
                    return False

            if port_open and is_aem_ready(LOCALHOST, self._port):
                consecutive_ready += 1
                if consecutive_ready >= _REQUIRED_READY_CHECKS:
                    self._emit(status, "INFO", f"AEM is ready on port {self._port}")
                    return True
            else:
                consecutive_ready = 0
            time.sleep(poll_interval_seconds)

        self._emit(
            status,
            "WARNING",
            f"AEM was not ready after {timeout_seconds} s (port {self._port}). See {self.launch_log}",
        )
        return False

    def stop(self, timeout_seconds: int, status: StatusCallback = _noop_status) -> None:
        """Stop gracefully, then force-kill if the port/process are not released in time."""
        if self.is_running():
            terminate_process_tree(self.pid)
            self._emit(status, "INFO", f"Stopping AEM (PID {self.pid})...")
        elif not is_port_open(self._port):
            self._emit(status, "INFO", "AEM is already stopped")
            return

        if self._wait_stopped(timeout_seconds):
            self._emit(status, "INFO", "AEM stopped")
            return

        self._emit(
            status,
            "WARNING",
            f"AEM did not stop within {timeout_seconds} s; forcing termination",
        )
        for pid in find_listening_pids(self._port):
            terminate_process_tree(pid, force=True)
        terminate_process_tree(self.pid, force=True)
        if self._wait_stopped(30):
            self._emit(status, "INFO", "AEM stopped (forced)")
        else:
            self._emit(status, "ERROR", f"Could not stop AEM (PID {self.pid}, port {self._port})")

    def _wait_stopped(self, timeout_seconds: float) -> bool:
        """Both the port and the JVM must be gone (the JVM may still hold repository files)."""
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if not is_port_open(self._port) and not self.is_running():
                return True
            time.sleep(1)
        return False

    @staticmethod
    def _emit(status: StatusCallback, level: str, message: str) -> None:
        logger.log(getattr(logging, level, logging.INFO), message)
        status(level, message)


def is_aem_ready(host: str, port: int, timeout: float = 2) -> bool:
    """True when ``/crx/packmgr/service.jsp`` reports ``ok``.

    Tries anonymously, then with admin/admin basic auth, then through the
    login form. Any network error (AEM restarting, connection reset, ...)
    simply means "not ready yet".
    """
    service_url = f"http://{host}:{port}/crx/packmgr/service.jsp"
    basic_token = base64.b64encode(b"admin:admin").decode("ascii")

    attempts = [
        lambda: _fetch(urlopen, Request(service_url), timeout),
        lambda: _fetch(
            urlopen,
            Request(service_url, headers={"Authorization": f"Basic {basic_token}"}),
            timeout,
        ),
        lambda: _fetch_with_form_login(host, port, service_url, timeout),
    ]
    for attempt in attempts:
        try:
            if _READY_MARKER in attempt():
                return True
        except HTTPError as exc:
            if exc.code >= 500:
                return False
        except (OSError, http.client.HTTPException, ValueError):
            return False
    return False


def _fetch(opener, request: Request, timeout: float) -> str:
    with opener(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def _fetch_with_form_login(host: str, port: int, service_url: str, timeout: float) -> str:
    opener = build_opener(HTTPCookieProcessor(CookieJar())).open
    login = Request(
        f"http://{host}:{port}/j_security_check",
        data=b"j_username=admin&j_password=admin&j_validate=true",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    _fetch(opener, login, timeout)
    return _fetch(opener, Request(service_url), timeout)
