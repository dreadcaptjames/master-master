# Building locally

The build scripts produce native, standalone applications **on the operating system they run on**
(PyInstaller does not cross-compile). Nothing depends on remote build infrastructure.

## What every build script does

1. Detects the OS and CPU architecture.
2. Finds Python 3.11–3.13 (Windows: the `py` launcher, then `python`; Linux/macOS: `python3.13` …
   `python3`; if none, a uv-managed Python is used when `uv` is installed).
3. Creates a private environment in `build/env-<platform>`; strategies in order: `uv venv`, `venv`,
   `virtualenv`, `venv --without-pip` + external pip. The system Python is never modified and `sudo`,
   `pacman`, `apt` or `brew` are never invoked.
4. Installs `requirements-build.txt`.
5. Runs the test suite offscreen and reports **passed, skipped and failed separately** (from JUnit XML).
   Use `--skip-tests` to package anyway; the summary then states "Tests NOT run".
6. Packages with `packaging/audio_mastering.spec` (Qt plugins, themes, icons and the FFmpeg manifest
   included; Windows icon embedded in the .exe; macOS `.app` bundle with `.icns`).
7. Runs the packaged program with `--smoke-test` (offscreen GUI start, themes, icon, analysis).
8. Writes the archive to `dist-release/` with a `.sha256` file, and a complete log to `build/logs/`.

Options: `--dry-run`, `--skip-tests`, `--skip-smoke-test`, `--python PATH`, `--no-uv`, `--fresh`.

## Windows 10/11

Install Python 3.11, 3.12 or 3.13 from python.org (tick *Add python.exe to PATH*) and double-click
`BUILD_WINDOWS.bat`. The script switches the console to UTF-8 (`chcp 65001`, `PYTHONUTF8=1`), so file
names and logs never fail with CP1252 errors. The window icon and taskbar icon come from the embedded
`.ico` and an explicit AppUserModelID.

## Linux, Arch Linux, CachyOS

```bash
sudo pacman -S python uv libglvnd libxkbcommon fontconfig     # run yourself if missing; the script never uses sudo
./BUILD_LINUX.sh
```

Arch's Python is "externally managed" (PEP 668); the build always uses its own environment, so this is
not a problem. `uv` is preferred because Arch-based Python installations sometimes lack a working
`ensurepip`. The archive contains `install-desktop-entry.sh`, which installs a per-user launcher and icon
(`~/.local/share/applications`). The app runs on Wayland (`QT_QPA_PLATFORM=wayland`) and X11 (`xcb`);
Qt picks automatically.

## macOS (Intel and Apple Silicon)

Install Python 3.11–3.13 (python.org universal installer or Homebrew) and double-click
`BUILD_MACOS.command` (or run it in Terminal). The build targets the architecture of the Python used:
run it on an Intel Mac for x86_64 and on an Apple Silicon Mac for arm64 (or use an arm64/x86_64 Python
respectively).

### Signing and notarisation (public distribution)

Unsigned apps run on the build machine. To distribute to other Macs:

```bash
codesign --deep --force --options runtime --timestamp \
  --sign "Developer ID Application: Your Name (TEAMID)" dist/AudioMastering.app
ditto -c -k --keepParent dist/AudioMastering.app AudioMastering.zip
xcrun notarytool submit AudioMastering.zip --apple-id you@example.com --team-id TEAMID --wait
xcrun stapler staple dist/AudioMastering.app
```

This requires an Apple Developer account. On Windows, sign the executable with `signtool` and an
Authenticode certificate to avoid SmartScreen warnings.

## Installers

After packaging, the build also creates an installer where the platform's tooling is present:

* **Windows:** `…-windows-x64-setup.exe` built with Inno Setup 6 (`packaging/windows/installer.iss`).
  Install Inno Setup from jrsoftware.org; without it only the portable .zip is produced.
* **macOS:** `…-macos-<arch>.dmg` with the app and an *Applications* shortcut (`hdiutil`, built in).
* **Linux:** the `.tar.gz` contains `install.sh` / `uninstall.sh` for a per-user installation.

Use `--no-installer` to skip this step.

## Publishing a release

`.github/workflows/release.yml` runs `scripts/build_local.py` on Windows, macOS (Apple Silicon and Intel)
and Linux runners when a tag such as `v1.0.0` is pushed, then publishes a GitHub Release with all
installers, portable archives, the source archive and `SHA256SUMS.txt`. The release text comes from
`docs/RELEASE_NOTES.md`. Bump `__version__` in `audio_mastering/__init__.py` (and `pyproject.toml`)
before tagging a new version.

## Source archive

`python scripts/build_release.py` writes `AudioMastering-<version>-source.zip` and `.tar.gz` with
checksums to `dist-release/`.

## Regression baseline

`tests/test_regression.py` renders established synthetic recordings with default settings and compares
the metrics (and, on the same platform, the quantised output hash) with `tests/regression/baseline.json`.
GUI or packaging changes must not alter it. Regenerate only after an intentional audio-engine change:
`python scripts/update_regression_baseline.py`.
