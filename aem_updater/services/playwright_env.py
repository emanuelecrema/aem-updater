"""Playwright browser management (Chromium is needed to log in to Adobe and download the SDK)."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from aem_updater.paths import is_frozen
from aem_updater.services.process_utils import hidden_window_kwargs

logger = logging.getLogger(__name__)

BROWSERS_PATH_VAR = "PLAYWRIGHT_BROWSERS_PATH"


@dataclass(frozen=True)
class InstallResult:
    success: bool
    output_tail: str


class PlaywrightEnvironment:
    """Keeps Playwright browsers in an application-owned folder.

    This makes the frozen executable independent from any Python/Playwright
    installation on the machine.
    """

    def __init__(self, browsers_dir: Path) -> None:
        self._browsers_dir = browsers_dir

    @property
    def browsers_dir(self) -> Path:
        return self._browsers_dir

    def build_env(self, base_env: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ if base_env is None else base_env)
        self._browsers_dir.mkdir(parents=True, exist_ok=True)
        env[BROWSERS_PATH_VAR] = str(self._browsers_dir)
        return env

    @contextmanager
    def activated(self) -> Iterator[None]:
        """Temporarily point the current process at our browsers folder."""
        previous = os.environ.get(BROWSERS_PATH_VAR)
        os.environ[BROWSERS_PATH_VAR] = self.build_env()[BROWSERS_PATH_VAR]
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop(BROWSERS_PATH_VAR, None)
            else:
                os.environ[BROWSERS_PATH_VAR] = previous

    def is_chromium_installed(self) -> bool:
        try:
            from playwright.sync_api import sync_playwright

            with self.activated(), sync_playwright() as playwright:
                return Path(playwright.chromium.executable_path).exists()
        except Exception as exc:  # Playwright raises various error types here
            logger.warning("Could not check the Playwright Chromium installation: %s", exc)
            return False

    def install_chromium(self, on_output: Callable[[str], None]) -> InstallResult:
        """Run ``playwright install chromium``, streaming its output line by line."""
        tail: deque[str] = deque(maxlen=10)

        def emit(line: str) -> None:
            tail.append(line)
            logger.info("[playwright] %s", line)
            on_output(line)

        try:
            command, env = self._install_command()
            emit(f"Running: {' '.join(command)}")
            emit(f"{BROWSERS_PATH_VAR}={env[BROWSERS_PATH_VAR]}")
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                env=env,
                **hidden_window_kwargs(),
            )
            assert process.stdout is not None
            for line in process.stdout:
                if line.strip():
                    emit(line.rstrip())
            return_code = process.wait()
        except Exception as exc:
            emit(f"Error during installation: {exc}")
            return InstallResult(False, "\n".join(tail))

        if return_code != 0:
            emit(f"Installer exited with code {return_code}")
        return InstallResult(return_code == 0, "\n".join(tail))

    def _install_command(self) -> tuple[list[str], dict[str, str]]:
        if is_frozen():
            # sys.executable is this application: call Playwright's bundled
            # Node.js driver directly instead of "python -m playwright".
            from playwright._impl._driver import compute_driver_executable, get_driver_env

            node, cli = compute_driver_executable()
            return [node, cli, "install", "chromium"], self.build_env(get_driver_env())
        return [sys.executable, "-m", "playwright", "install", "chromium"], self.build_env()
