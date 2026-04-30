# AEM Updater

A modern desktop application to manage Adobe Experience Manager (AEM) instances and check for available updates.

## Features

- **Graphical dashboard** to view all your AEM instances
- **File menu** with `Add instance` and `Exit`
- **Automatic version checking** for available AEM releases
- **Download and update** instances directly from the interface
- **Configuration management** via `instances.json` (GUI + JSON)
- **Progress monitoring** with download progress bar

## Prerequisites

- Python 3.8+
- pip (Python package manager)

## Installation

1. Clone or download the project
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Getting Started

Run the application with:
```bash
python main.py
```

This will launch the desktop GUI application.

## Configuration

### Instances File (`instances.json`)

The application reads and writes `instances.json` as a JSON array of instances.

You can still edit the file manually, but you can now also add instances from the GUI via `File > Add instance`.

Example:

```json
[
    {
        "path": "~/path/to/aem/instance/aem-sdk-quickstart.jar",
        "name": "Development Instance"
    },
    {
        "path": "~/path/to/another/aem/instance-folder"
    }
]
```

Notes:

- `path` can be either a quickstart `.jar` file or an instance folder.
- `name` is optional.

### Environment Variables

You can customize the application behavior using environment variables:

- `AEM_RELEASE_NOTES_URL`: URL for the release notes page
- `AEM_MAINTENANCE_RELEASE_NOTES_URL`: URL for maintenance release notes
- `AEM_SOFTWARE_DISTRIBUTION_URL`: Adobe Software Distribution URL

## Project Structure

```
aem-updater/
├── main.py                    # Application entry point
├── config.py                  # Application configuration
├── context.py                 # Application context
├── gui/
│   └── app.py                # GUI implementation (CustomTkinter)
├── models/
│   ├── instance.py           # AEM instance model
│   └── release.py            # AEM release model
├── services/
│   ├── adobe_release_service.py    # Fetch release information
│   ├── http_client.py              # HTTP client
│   ├── local_instance_service.py   # Local instance management
│   ├── parser_service.py           # HTML parsing
│   └── updater_service.py          # Update logic
├── storage/
│   ├── file_state_repository.py    # State persistence
│   └── instances_config_repository.py # Instance configuration
└── utils/
    └── logging_utils.py            # Logging utilities
```

## Usage

1. **Add instances**: Use `File > Add instance` (or edit `instances.json` manually)
2. **Load instances**: The application automatically loads instances on startup
3. **Check updates**: Click "Check AEM" to verify available versions
4. **Download and update**: Select an instance and run the update flow
5. **Exit application**: Use `File > Exit`

## Dependencies

- `requests>=2.32.0` - HTTP requests
- `beautifulsoup4>=4.12.0` - HTML parsing
- `playwright>=1.53.0` - Browser automation
- `customtkinter>=5.2.2` - Modern GUI toolkit

---

**Note**: Make sure you have the necessary permissions to modify the AEM instances installed on your system.
