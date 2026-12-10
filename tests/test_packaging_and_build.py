"""Resource packaging, icons, build-script logic and local build execution."""

import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_local  # noqa: E402


def test_required_resources_exist():
    icons = ROOT / "assets" / "icons"
    for name in ("app.ico", "app.icns", "app.png", "app_256.png", "app_512.png", "app_16.png"):
        assert (icons / name).stat().st_size > 100, name
    assert len(list((ROOT / "assets" / "themes").glob("*.json"))) == 5
    assert (ROOT / "assets" / "ffmpeg_sources.json").exists()
    for f in ("BUILD_WINDOWS.bat", "BUILD_LINUX.sh", "BUILD_MACOS.command", "pyproject.toml", "requirements.txt",
              "README.md", "packaging/audio_mastering.spec", "scripts/build_local.py", "scripts/build_release.py",
              "scripts/bootstrap.py", "scripts/diagnostics.py", "examples/example_mix.flac"):
        assert (ROOT / f).exists(), f


def test_icon_containers_are_valid():
    ico = (ROOT / "assets" / "icons" / "app.ico").read_bytes()
    reserved, kind, count = struct.unpack("<HHH", ico[:6])
    assert (reserved, kind) == (0, 1) and count >= 5
    icns = (ROOT / "assets" / "icons" / "app.icns").read_bytes()
    assert icns[:4] == b"icns" and struct.unpack(">I", icns[4:8])[0] == len(icns)
    assert b"ic08" in icns and b"ic10" in icns
    png = (ROOT / "assets" / "icons" / "app_256.png").read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


def test_spec_bundles_assets_and_icons():
    spec = (ROOT / "packaging" / "audio_mastering.spec").read_text(encoding="utf-8")
    assert "assets/themes" in spec and "assets/icons" in spec and "ffmpeg_sources.json" in spec
    assert "app.ico" in spec and "app.icns" in spec and "BUNDLE(" in spec
    assert "console=False" in spec


def test_resource_paths_resolve():
    from audio_mastering import paths
    from audio_mastering.desktop import icon_path

    assert paths.themes_dir().is_dir()
    assert icon_path(256).exists()


def test_platform_tag_and_archive_names():
    tag = build_local.platform_tag()
    assert tag.split("-")[0] in {"linux", "windows", "macos"}
    assert build_local.archive_name("linux-x64", "1.0.0") == "AudioMastering-1.0.0-linux-x64.tar.gz"
    assert build_local.archive_name("windows-x64", "1.0.0").endswith(".zip")
    assert build_local.archive_name("macos-arm64", "1.0.0").endswith(".zip")
    assert build_local.read_version() == __import__("audio_mastering").__version__


def test_environment_strategy_order(monkeypatch):
    monkeypatch.setattr(build_local.shutil, "which", lambda name: "/usr/bin/uv" if name == "uv" else None)
    assert build_local.environment_strategies(True) == ["uv", "venv", "virtualenv", "venv-without-pip"]
    assert build_local.environment_strategies(False)[0] == "venv"
    monkeypatch.setattr(build_local.shutil, "which", lambda name: None)
    assert "uv" not in build_local.environment_strategies(True)


def test_find_python_accepts_current_interpreter():
    exe = build_local.find_python()[0]
    ver = build_local.python_version(exe)
    assert ver is not None and (3, 11) <= ver <= (3, 13) or sys.version_info[:2] > (3, 13)


def test_python_environment_creation(tmp_path):
    log = build_local.Logger(tmp_path / "log.txt")
    try:
        env_python, strategy = build_local.create_environment(sys.executable, tmp_path / "env", log, use_uv=False)
    finally:
        log.close()
    assert env_python.exists()
    assert strategy in ("venv", "virtualenv", "venv-without-pip")
    out = subprocess.run([str(env_python), "-c", "import sys; print(sys.prefix)"], capture_output=True, text=True,
                         encoding="utf-8")
    assert str(tmp_path / "env") in out.stdout


def test_junit_summary_distinguishes_skipped(tmp_path):
    xml = tmp_path / "j.xml"
    xml.write_text('<testsuites><testsuite tests="10" skipped="3" failures="1" errors="0"></testsuite></testsuites>',
                   encoding="utf-8")
    s = build_local.parse_junit(xml)
    assert (s.passed, s.skipped, s.failed) == (6, 3, 1)
    assert "6 passed, 3 skipped, 1 failed" in s.describe()
    assert build_local.TestSummary().describe() == "Tests NOT run"


def test_local_build_command_dry_run_executes():
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_local.py"), "--dry-run"], capture_output=True,
                          text=True, encoding="utf-8", cwd=ROOT)
    assert proc.returncode == 0
    assert "PyInstaller" in proc.stdout and "smoke test" in proc.stdout.lower()


def test_checksum_file(tmp_path):
    f = tmp_path / "a.zip"
    f.write_bytes(b"abc")
    out = build_local.write_checksum(f)
    assert out.read_text(encoding="utf-8").startswith("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")


@pytest.mark.posix_only
def test_shell_build_scripts_parse():
    for script in ("BUILD_LINUX.sh", "BUILD_MACOS.command", "packaging/install-desktop-entry.sh"):
        res = subprocess.run(["bash", "-n", str(ROOT / script)], capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
        assert os.access(ROOT / script, os.X_OK), f"{script} is not executable"


@pytest.mark.linux_only
def test_linux_script_refuses_without_sudo_usage():
    text = (ROOT / "BUILD_LINUX.sh").read_text(encoding="utf-8")
    code_lines = [ln for ln in text.splitlines() if not ln.strip().startswith(("#", "echo"))]
    assert not any("sudo " in ln or "pacman " in ln for ln in code_lines)
    assert "uv" in text


def test_windows_batch_is_crlf_and_utf8():
    data = (ROOT / "BUILD_WINDOWS.bat").read_bytes()
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")
    text = data.decode("utf-8")
    assert "chcp 65001" in text and "PYTHONUTF8=1" in text
    assert "py -%%V" in text


@pytest.mark.windows_only
def test_windows_batch_dry_run():
    proc = subprocess.run(["cmd", "/c", str(ROOT / "BUILD_WINDOWS.bat"), "--dry-run"], capture_output=True, text=True,
                          env=dict(os.environ, CI="1"), cwd=ROOT)
    assert proc.returncode == 0
    assert "PyInstaller" in proc.stdout


def test_desktop_entry_contents(tmp_path):
    from audio_mastering.desktop import desktop_entry

    text = desktop_entry('"/opt/AudioMastering/AudioMastering"', "audio-mastering")
    assert text.startswith("[Desktop Entry]") and "Icon=audio-mastering" in text and "Exec=" in text


@pytest.mark.linux_only
def test_linux_desktop_entry_install(tmp_path):
    from audio_mastering.desktop import install_linux_desktop_entry

    files = install_linux_desktop_entry('"/opt/app"', home=tmp_path)
    assert all(f.exists() for f in files)
    assert files[0].suffix == ".desktop"


@pytest.mark.packaging
def test_full_pyinstaller_build_and_smoke_test():
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_local.py"), "--skip-tests"], cwd=ROOT,
                          capture_output=True, text=True, encoding="utf-8", timeout=3600)
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-3000:]
    assert "Smoke test: passed" in proc.stdout


def test_installer_definitions():
    assert build_local.installer_name("windows-x64", "1.0.0") == "AudioMastering-1.0.0-windows-x64-setup.exe"
    assert build_local.installer_name("macos-arm64", "1.0.0") == "AudioMastering-1.0.0-macos-arm64.dmg"
    assert build_local.installer_name("linux-x64", "1.0.0") is None
    iss = (ROOT / "packaging" / "windows" / "installer.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss and "app.ico" in iss and "{uninstallexe}" in iss
    wf = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for runner in ("windows-2022", "macos-15", "macos-15-intel", "ubuntu-22.04"):
        assert runner in wf
    assert "scripts/build_local.py" in wf and (ROOT / "docs" / "RELEASE_NOTES.md").exists()


@pytest.mark.posix_only
def test_linux_install_scripts():
    for name in ("install.sh", "uninstall.sh"):
        script = ROOT / "packaging" / "linux" / name
        assert subprocess.run(["bash", "-n", str(script)]).returncode == 0
        assert os.access(script, os.X_OK)


@pytest.mark.linux_only
def test_desktop_entry_ignores_empty_xdg_data_home(tmp_path, monkeypatch):
    from audio_mastering import desktop

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", "")
    monkeypatch.setattr(desktop.Path, "home", classmethod(lambda cls: tmp_path))
    files = desktop.install_linux_desktop_entry('"/opt/app"')
    assert all(f.is_absolute() and str(f).startswith(str(tmp_path)) for f in files)
