# AEM Updater

Desktop application that keeps local **AEM as a Cloud Service SDK** instances up to date.

- Dashboard of your local AEM instances with their version and update status
- Checks Adobe release notes for the latest SDK version (feature train + maintenance release)
- Downloads the SDK from Adobe Software Distribution (through a real browser session, so you can log in)
- Prepares and initializes the new instance, migrates `/content` with **oak-upgrade**, carries over the
  secrets configuration and swaps folders, keeping the old instance as a timestamped backup

## Download and run

Get the executable for your OS from the [Releases](../../releases) page (or from the *Artifacts* of a
[Build workflow](../../actions/workflows/build.yml) run) and start it — no Python required.

| Platform | File |
|----------|------|
| Windows  | `aem-updater-<version>-windows-x64.exe` |
| Linux (Ubuntu 22.04+) | `aem-updater-<version>-linux-x64` (run `chmod +x` first) |

Requirements on the machine:

- **Java** (the version required by the AEM SDK) on `PATH`, or `JAVA_HOME` set
- On first update the app offers to install **Playwright Chromium** (~150 MB) automatically

## Usage

1. `File > Add instance...` (Ctrl+N): select the quickstart `.jar` or the instance folder
2. The latest release is checked at startup (or with **Check AEM**)
3. Select an instance marked *Up to date: No* and click **Update instance**
4. Follow the update window: log in to Adobe in the browser if requested, then answer the questions
   (stop the running instance on port 4502, run Oak Upgrade, copy secrets)

At the end `<instance>` contains the new version and the previous one is kept as `<instance>_backup_<timestamp>`.

### Where data is stored

| What | Windows | Linux |
|------|---------|-------|
| `instances.json`, `state.json`, `aem-updater.log` | `%APPDATA%\aem-updater` | `~/.config/aem-updater` |
| SDK cache, oak-upgrade jar, browser profile, Chromium | `%LOCALAPPDATA%\aem-updater` | `~/.cache/aem-updater` |

`File > Open data folder` opens the first one. Files created by older versions in the working directory are
copied there automatically on first start.

`instances.json` can also be edited by hand:

```json
[
    {"path": "~/aem/author/aem-sdk-quickstart.jar", "name": "Local author"},
    {"path": "~/aem/publish"}
]
```

### Environment variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `AEM_DATA_DIR` / `AEM_CACHE_DIR` | see table above | Base folders |
| `AEM_INSTANCES_FILE`, `AEM_STATE_FILE`, `AEM_LOG_FILE` | inside `AEM_DATA_DIR` | Single files |
| `AEM_LOG_LEVEL` | `INFO` | Log verbosity |
| `AEM_PORT` / `AEM_DEBUG_PORT` | `4502` / `45022` | Ports used to initialize the new instance |
| `AEM_STARTUP_TIMEOUT` / `AEM_SHUTDOWN_TIMEOUT` | `600` / `300` s | AEM start/stop timeouts |
| `AEM_DOWNLOAD_TIMEOUT` / `AEM_PAGE_LOAD_TIMEOUT` | `300` / `600` s | SDK download and Adobe login timeouts |
| `AEM_DOWNLOADS_DIR`, `AEM_SDK_CACHE_DIR`, `AEM_BROWSER_PROFILE_DIR`, `AEM_PLAYWRIGHT_BROWSERS_DIR` | | Override single folders |
| `AEM_RELEASE_NOTES_URL`, `AEM_MAINTENANCE_RELEASE_NOTES_URL`, `AEM_SOFTWARE_DISTRIBUTION_URL` | Adobe URLs | Sources |
| `AEM_MAVEN_REPOSITORY_URL` | `https://repo1.maven.org/maven2` | Maven repository the oak-upgrade jar is downloaded from |
| `AEM_OAK_UPGRADE_VERSION` | latest release | Pin a specific oak-upgrade version (e.g. `1.92.0`) |
| `AEM_OAK_UPGRADE_CACHE_DIR` | `<AEM_CACHE_DIR>/oak-upgrade` | oak-upgrade jar cache |

The oak-upgrade jar is not bundled in the executable. When Oak Upgrade is chosen during an update, the latest
release is looked up on Maven Central, downloaded if it is not cached yet (checksum verified), and older cached
versions are deleted. Without network access the cached jar is used. Oak 2.x requires Java 17 or later.

## Building the executable

PyInstaller cannot cross-compile, so each executable is built on its own OS. There are two easy ways.

### 1. GitHub Actions (both platforms, no local setup)

- **Actions > Build > Run workflow**: builds Windows and Linux; download them from the run's *Artifacts*.
- **Tag a release**: `git tag v1.1.0 && git push origin v1.1.0` builds both and attaches them to a GitHub Release.

### 2. Locally

```bash
./build.sh          # Linux  -> dist/aem-updater
build.bat           # Windows (double-click works too) -> dist\aem-updater.exe
python build.py     # same thing, any OS
```

The script creates an isolated virtualenv in `.build-venv/`, installs the dependencies, runs the tests and
calls PyInstaller. A versioned copy (e.g. `dist/aem-updater-1.1.0-windows-x64.exe`) is ready to share.

Prerequisites: Python 3.10+ (on Ubuntu also `sudo apt install python3-venv python3-tk`).
From WSL you can build the Linux executable; for Windows use `build.bat` from Windows (on a copy of the
repository on a Windows drive) or GitHub Actions.

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt

python main.py                     # or: python -m aem_updater
pytest                             # tests
ruff check . && ruff format .      # lint / format
```

### Project structure

```
aem_updater/
├── app.py                  # Bootstrap: config, logging, GUI, fatal errors
├── config.py               # Configuration (AEM_* environment variables)
├── context.py              # Service wiring
├── paths.py                # Data/cache folders
├── core/                   # Pure logic: versions, instance model, .properties files
├── storage/                # instances.json / state.json (atomic writes)
├── services/
│   ├── release_service.py      # Latest release from Adobe release notes
│   ├── version_checker.py      # Refreshes the "latest verified" version
│   ├── local_instance_service.py
│   ├── sdk_service.py          # SDK cache + download (Playwright)
│   ├── playwright_env.py       # Chromium install/check
│   ├── aem_process.py          # Start / readiness / stop of AEM
│   ├── oak_upgrade.py          # Content migration
│   ├── oak_upgrade_jar.py      # oak-upgrade jar download from Maven + cache
│   ├── instance_files.py       # Prepare folder, secrets, swap
│   ├── process_utils.py        # Java, ports, processes
│   └── update_workflow.py      # The whole update, UI-independent
└── gui/                    # CustomTkinter windows
tests/                      # pytest suite
build.py                    # Executable build (used by build.sh / build.bat / CI)
aem_updater.spec            # PyInstaller configuration
```
