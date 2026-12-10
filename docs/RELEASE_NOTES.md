Offline audio mastering workstation: whole-song analysis, automatic and conservative mastering decisions,
Dynamic / Balanced / Dense candidates with adaptive revisions, synchronised A/B listening at matched loudness,
and verified WAV, MP3 and M4A export. Everything runs locally; audio is never uploaded.

## Downloads

| Platform | Installer | Portable |
| --- | --- | --- |
| Windows 10/11 (x64) | `AudioMastering-<version>-windows-x64-setup.exe` | `…-windows-x64.zip` |
| macOS Apple Silicon (M1 or newer) | `AudioMastering-<version>-macos-arm64.dmg` | `…-macos-arm64.zip` |
| macOS Intel | `AudioMastering-<version>-macos-x64.dmg` | `…-macos-x64.zip` |
| Linux x64 (incl. Arch, CachyOS, Ubuntu, Fedora) | `AudioMastering-<version>-linux-x64.tar.gz` with `install.sh` | same archive |

`SHA256SUMS.txt` lists the checksum of every file. The source code archive is attached as well.

## Installing

**Windows.** Run the setup file. It installs for your user without administrator rights (an all-users
install can be chosen) and adds a Start-menu entry and an uninstaller. The installer is not code-signed,
so Windows SmartScreen may warn: choose *More info → Run anyway*.

**macOS.** Open the .dmg and drag *AudioMastering* into *Applications*. The app is not notarised by Apple,
so the first launch is blocked: right-click the app → *Open* → *Open*, or allow it in *System Settings →
Privacy & Security → Open Anyway*. Choose the .dmg that matches your Mac (Apple menu → About This Mac:
"Apple M…" = Apple Silicon, "Intel" = Intel).

**Linux.** Extract the archive and run `./install.sh`. It installs for your user into
`~/.local/opt/AudioMastering` and adds an application-menu entry, an icon and an `audio-mastering`
command; no root needed. `./uninstall.sh` removes it. You can also run `AudioMastering/AudioMastering`
directly without installing. Qt needs `libEGL`, `libxkbcommon` and `fontconfig`, which desktop systems
normally have (Arch/CachyOS: `libglvnd libxkbcommon fontconfig`). Works on Wayland and X11.

**MP3 / M4A export** needs FFmpeg. The app uses a system FFmpeg if present; otherwise the Export workspace
can download a pinned, SHA-256-verified copy into its private folder after you approve it.

## Notes

* Technical checks and scores are not a substitute for listening; compare the original and the master at
  matched loudness before release.
* Each build was produced on its own operating system by the same script you can run locally
  (`BUILD_WINDOWS.bat`, `BUILD_LINUX.sh`, `BUILD_MACOS.command`), which runs the test suite and a startup
  smoke test of the packaged application before packaging.
* Preferences, reports and logs are stored in your user profile, never in the folder you export to.
