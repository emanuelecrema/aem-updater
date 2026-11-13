"""Cross-platform helpers for Java, TCP ports and external processes."""

from __future__ import annotations

import logging
import os
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

IS_WINDOWS = os.name == "nt"
LOCALHOST = "127.0.0.1"


class JavaNotFoundError(RuntimeError):
    pass


def find_java() -> str:
    """Return the ``java`` executable from PATH, falling back to ``JAVA_HOME``."""
    found = shutil.which("java")
    if found:
        return found
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = Path(java_home) / "bin" / ("java.exe" if IS_WINDOWS else "java")
        if candidate.is_file():
            return str(candidate)
    raise JavaNotFoundError(
        "Java not found. Install the JDK required by the AEM SDK (e.g. Java 21) and add it to PATH or set JAVA_HOME."
    )


def hidden_window_kwargs() -> dict[str, Any]:
    """``subprocess`` arguments that avoid flashing a console window on Windows."""
    if not IS_WINDOWS:
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return {"startupinfo": startupinfo, "creationflags": subprocess.CREATE_NO_WINDOW}


def is_port_open(port: int, host: str = LOCALHOST, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def find_listening_pids(port: int) -> list[int]:
    """PIDs of the processes *listening* on ``port`` (never clients connected to it)."""
    pids = _find_listening_pids_windows(port) if IS_WINDOWS else _find_listening_pids_posix(port)
    return sorted(pid for pid in set(pids) if pid > 0 and pid != os.getpid())


def _run_quiet(command: list[str]) -> str:
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, **hidden_window_kwargs())
    except (FileNotFoundError, OSError):
        return ""
    return f"{result.stdout or ''}\n{result.stderr or ''}"


def _find_listening_pids_windows(port: int) -> list[int]:
    pids = []
    for line in _run_quiet(["netstat", "-ano", "-p", "tcp"]).splitlines():
        parts = line.split()
        # Proto  Local Address  Foreign Address  State  PID
        if len(parts) < 5 or parts[0].upper() != "TCP":
            continue
        local_address, foreign_address, pid_token = parts[1], parts[2], parts[-1]
        # Listening sockets have no remote peer ("0.0.0.0:0" / "[::]:0"); this
        # check does not depend on the localized "LISTENING" state label.
        if local_address.endswith(f":{port}") and foreign_address.endswith(":0") and pid_token.isdigit():
            pids.append(int(pid_token))
    return pids


def _find_listening_pids_posix(port: int) -> list[int]:
    if shutil.which("lsof"):
        output = _run_quiet(["lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"])
        return [int(token) for token in output.split() if token.isdigit()]
    if shutil.which("fuser"):
        # "fuser PORT/tcp" matches sockets whose *local* port is PORT.
        output = _run_quiet(["fuser", f"{port}/tcp"])
        return [int(token) for token in output.replace(f"{port}/tcp:", " ").split() if token.isdigit()]
    logger.warning("Neither lsof nor fuser is available: cannot find the process on port %s", port)
    return []


def terminate_process_tree(pid: int, force: bool = False) -> None:
    """Ask a process (and its children) to stop; ``force`` kills it."""
    if pid <= 0:
        return
    if IS_WINDOWS:
        command = ["taskkill", "/PID", str(pid), "/T"]
        if force:
            command.append("/F")
        _run_quiet(command)
        return

    sig = signal.SIGKILL if force else signal.SIGTERM
    try:
        # Processes started by us are session leaders (start_new_session=True),
        # so their PID is also their process-group id.
        os.killpg(pid, sig)
        return
    except (ProcessLookupError, PermissionError):
        pass
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass
    except PermissionError as exc:
        logger.warning("Not allowed to stop process %s: %s", pid, exc)


def free_port(port: int, timeout_seconds: int = 60) -> None:
    """Stop whatever listens on ``port``; force-kill it if it does not exit in time."""
    if not is_port_open(port):
        return

    pids = find_listening_pids(port)
    logger.warning("Port %s is in use by PID(s) %s; stopping them", port, pids or "unknown")
    for pid in pids:
        terminate_process_tree(pid)
    if _wait_port_closed(port, timeout_seconds):
        return

    logger.warning("Port %s still in use after %s s; forcing kill", port, timeout_seconds)
    for pid in find_listening_pids(port):
        terminate_process_tree(pid, force=True)
    if not _wait_port_closed(port, 15):
        raise RuntimeError(f"Port {port} is still in use: stop the running AEM instance manually.")


def _wait_port_closed(port: int, timeout_seconds: float) -> bool:
    deadline = time.monotonic() + max(timeout_seconds, 1)
    while time.monotonic() < deadline:
        if not is_port_open(port):
            logger.info("Port %s is now free", port)
            return True
        time.sleep(1)
    return False
