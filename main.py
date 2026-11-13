"""Entry point used by ``python main.py`` and by the PyInstaller build."""

from aem_updater.app import main

if __name__ == "__main__":
    raise SystemExit(main())
