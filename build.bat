@echo off
REM Build the Windows executable (dist\aem-updater.exe). Same as: py build.py
REM Can be launched with a double-click.
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 build.py %*
) else (
    python build.py %*
)
set "RESULT=%ERRORLEVEL%"

if not defined CI pause
exit /b %RESULT%
