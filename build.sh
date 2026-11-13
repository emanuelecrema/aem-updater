#!/usr/bin/env bash
# Build the Linux executable (dist/aem-updater). Same as: python3 build.py
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
exec python3 build.py "$@"
