#!/usr/bin/env python3
"""Build the standalone AEM Updater executable for the current operating system.

    python build.py              # Windows -> dist/aem-updater.exe, Linux -> dist/aem-updater

Steps: create an isolated build virtualenv (.build-venv/<platform>), install the
dependencies, run the tests, run PyInstaller and copy the result to a versioned
file name (e.g. dist/aem-updater-1.1.0-windows-x64.exe) ready to be shared.

PyInstaller cannot cross-compile: build on Windows for Windows and on Linux for
Linux, or let GitHub Actions build both (.github/workflows/build.yml).
"""

from __future__ import annotations

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
SPEC_FILE = ROOT / "aem_updater.spec"
IS_WINDOWS = os.name == "nt"
MIN_PYTHON = (3, 10)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--no-venv",
        action="store_true",
        help="use the current Python environment instead of a dedicated build virtualenv (CI)",
    )
    parser.add_argument("--skip-tests", action="store_true", help="do not run the test suite before building")
    args = parser.parse_args()

    try:
        check_prerequisites()
        python = sys.executable if args.no_venv else ensure_build_venv()
        step("Installing dependencies")
        run([python, "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
        run([python, "-m", "pip", "install", "--quiet", "-r", str(ROOT / "requirements-dev.txt")])
        if not args.skip_tests:
            step("Running tests")
            run([python, "-m", "pytest", "-q"])
        executable = build_executable(python)
    except BuildError as exc:
        print(f"\nBUILD FAILED: {exc}", file=sys.stderr)
        return 1

    size_mb = executable.stat().st_size / 1024 / 1024
    print(f"\nBuild complete: {executable} ({size_mb:.0f} MB)")
    print(f"Versioned copy: {versioned_copy(executable)}")
    print("\nOn first use of 'Update instance' the app offers to install Playwright Chromium automatically.")
    return 0


class BuildError(RuntimeError):
    pass


def step(message: str) -> None:
    print(f"==> {message}", flush=True)


def run(command: list[str]) -> None:
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode != 0:
        raise BuildError(f"command failed ({result.returncode}): {' '.join(command)}")


def check_prerequisites() -> None:
    if sys.version_info < MIN_PYTHON:
        raise BuildError(f"Python {'.'.join(map(str, MIN_PYTHON))}+ is required, found {platform.python_version()}")
    try:
        import tkinter  # noqa: F401
    except ImportError:
        hint = "sudo apt install python3-tk" if sys.platform.startswith("linux") else "reinstall Python with Tcl/Tk"
        raise BuildError(f"Tkinter is not available in this Python ({hint})") from None


def ensure_build_venv() -> str:
    venv_dir = ROOT / ".build-venv" / f"{sys.platform}-py{sys.version_info.major}{sys.version_info.minor}"
    python = venv_dir / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")
    if not python.exists():
        step(f"Creating build virtualenv in {venv_dir.relative_to(ROOT)}")
        result = subprocess.run([sys.executable, "-m", "venv", str(venv_dir)])
        if result.returncode != 0 or not python.exists():
            shutil.rmtree(venv_dir, ignore_errors=True)
            hint = " (on Ubuntu: sudo apt install python3-venv)" if sys.platform.startswith("linux") else ""
            raise BuildError(f"could not create the virtualenv{hint}")
    return str(python)


def build_executable(python: str) -> Path:
    step("Building executable with PyInstaller")
    shutil.rmtree(BUILD_DIR, ignore_errors=True)
    shutil.rmtree(DIST_DIR, ignore_errors=True)
    run([python, "-m", "PyInstaller", "--noconfirm", "--clean", str(SPEC_FILE)])

    executable = DIST_DIR / ("aem-updater.exe" if IS_WINDOWS else "aem-updater")
    if not executable.exists():
        raise BuildError(f"PyInstaller did not produce {executable}")

    step("Verifying the executable")
    run([str(executable), "--self-check"])
    return executable


def versioned_copy(executable: Path) -> Path:
    target = executable.with_name(f"aem-updater-{app_version()}-{platform_tag()}{executable.suffix}")
    shutil.copy2(executable, target)
    return target


def app_version() -> str:
    text = (ROOT / "aem_updater" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else "dev"


def platform_tag() -> str:
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(machine, machine)
    return f"{system}-{arch}"


if __name__ == "__main__":
    sys.exit(main())
