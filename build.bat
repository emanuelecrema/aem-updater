@echo off
REM Build script for AEM Updater (Windows)
REM Produces a single standalone executable in dist\aem-updater.exe

cd /d "%~dp0"

echo =^> Activating virtual environment...
if not exist "venv\Scripts\activate.bat" (
    echo ERROR: venv not found. Run: python -m venv venv ^&^& pip install -r requirements.txt
    exit /b 1
)
call venv\Scripts\activate.bat

echo =^> Installing PyInstaller (if not already installed)...
pip install pyinstaller --quiet

echo =^> Cleaning previous build...
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo =^> Building standalone executable...
pyinstaller aem_updater.spec

echo.
echo =^> Build complete! Executable is at: dist\aem-updater.exe
echo.
echo NOTE: Playwright Chromium browser is NOT bundled in the executable.
echo       Users who need the download/update feature must run once:
echo       python -m playwright install chromium
echo.
pause
