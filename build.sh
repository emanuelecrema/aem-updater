#!/usr/bin/env bash
# Build script for AEM Updater
# Produces a single standalone executable in dist/aem-updater

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "==> Activating virtual environment..."
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
else
    echo "ERROR: venv not found. Run: python3 -m venv venv && pip install -r requirements.txt"
    exit 1
fi

echo "==> Installing PyInstaller (if not already installed)..."
pip install pyinstaller --quiet

echo "==> Installing project dependencies..."
pip install -r requirements.txt --quiet

echo "==> Cleaning previous build..."
rm -rf build/ dist/

echo "==> Building standalone executable..."
pyinstaller aem_updater.spec

echo ""
echo "==> Build complete! Executable is at: dist/aem-updater"
echo ""
echo "NOTE: Playwright Chromium browser is NOT bundled in the executable."
echo "      Users who need the download/update feature must run once:"
echo "      ./dist/aem-updater  (first launch), then if prompted:"
echo "      python -m playwright install chromium"
echo ""
echo "      Alternatively, distribute Playwright's browser cache (~/.cache/ms-playwright)"
echo "      or instruct users to install it separately."
