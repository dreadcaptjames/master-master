@echo off
REM Local build for Windows 10/11. Creates a private build environment, runs the tests,
REM packages with PyInstaller (icon embedded), smoke-tests the executable and writes
REM dist-release\AudioMastering-<version>-windows-x64.zip and .sha256.
REM Extra arguments are passed to scripts\build_local.py (e.g. --skip-tests, --dry-run, --fresh).
setlocal EnableExtensions
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"

if not "%OS%"=="Windows_NT" (
    echo This script is for Windows. Use BUILD_LINUX.sh or BUILD_MACOS.command instead.
    exit /b 1
)

set "PY="
for %%V in (3.13 3.12 3.11) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if (3,11) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
    where uv >nul 2>&1 && (
        echo No Python 3.11-3.13 found; using a uv-managed Python 3.12.
        uv run --no-project --python 3.12 scripts\build_local.py %*
        exit /b %ERRORLEVEL%
    )
    echo ERROR: Python 3.11, 3.12 or 3.13 is required.
    echo Install it from https://www.python.org/downloads/windows/ ^(tick "Add python.exe to PATH"^) or install uv.
    pause
    exit /b 1
)

echo Using %PY%
%PY% scripts\build_local.py %*
set STATUS=%ERRORLEVEL%
if not "%STATUS%"=="0" (
    echo.
    echo Build failed with exit code %STATUS%. See build\logs\ for the full log.
)
if "%CI%"=="" pause
exit /b %STATUS%
