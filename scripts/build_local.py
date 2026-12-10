#!/usr/bin/env python3
"""Local, self-contained build of the desktop application.

Steps (each is logged to build/logs/):

1. detect the operating system and CPU architecture
2. find a suitable Python (3.11+)
3. create a private build environment (uv, venv, virtualenv, or venv
   without pip + external pip, in that order) - the system Python is never
   modified
4. install the dependencies into that environment
5. run the automated tests (passed / skipped / failed are reported separately)
6. package with PyInstaller (Qt resources, themes and icons included)
7. run the packaged application's startup smoke test
8. create a distributable archive and its SHA-256 checksum

Usage:  python scripts/build_local.py [--skip-tests] [--dry-run] [--python PATH] [--no-uv]
PyInstaller does not cross-compile; run this on each target operating system.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "AudioMastering"
MIN_PY = (3, 11)
MAX_PY = (3, 13)


class BuildError(Exception):
    def __init__(self, step: str, message: str, hint: str = ""):
        super().__init__(message)
        self.step, self.message, self.hint = step, message, hint


# --------------------------------------------------------------------------- platform


def platform_tag() -> str:
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux" if sys.platform.startswith("linux") else sys.platform)
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine or "unknown")
    return f"{system}-{arch}"


def read_version() -> str:
    text = (ROOT / "audio_mastering" / "__init__.py").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("__version__"):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return "0.0.0"


def archive_name(tag: str, version: str) -> str:
    ext = "tar.gz" if tag.startswith("linux") else "zip"
    return f"{APP_NAME}-{version}-{tag}.{ext}"


def venv_python(env_dir: Path) -> Path:
    if os.name == "nt":
        return env_dir / "Scripts" / "python.exe"
    return env_dir / "bin" / "python"


def packaged_executable(dist: Path) -> Path:
    if sys.platform == "win32":
        return dist / APP_NAME / f"{APP_NAME}.exe"
    if sys.platform == "darwin":
        return dist / f"{APP_NAME}.app" / "Contents" / "MacOS" / APP_NAME
    return dist / APP_NAME / APP_NAME


# --------------------------------------------------------------------------- logging


@dataclass
class Logger:
    path: Path
    lines: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(self.path, "w", encoding="utf-8")

    def __call__(self, message: str = "") -> None:
        print(message, flush=True)
        self._fh.write(message + "\n")
        self._fh.flush()

    def raw(self, text: str) -> None:
        self._fh.write(text)
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


def run(cmd: list[str], log: Logger, step: str, env: dict | None = None, cwd: Path | None = None,
        timeout: int | None = None, check: bool = True, hint: str = "") -> subprocess.CompletedProcess:
    log(f"$ {' '.join(shlex.quote(str(c)) for c in cmd)}")
    merged = dict(os.environ)
    merged.update(env or {})
    merged.setdefault("PYTHONUTF8", "1")
    merged.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        proc = subprocess.run([str(c) for c in cmd], cwd=str(cwd or ROOT), env=merged, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except FileNotFoundError as exc:
        raise BuildError(step, f"Command not found: {cmd[0]}", hint) from exc
    except subprocess.TimeoutExpired as exc:
        raise BuildError(step, f"Timed out after {timeout} s: {' '.join(map(str, cmd))}", hint) from exc
    log.raw(proc.stdout or "")
    log.raw(proc.stderr or "")
    tail = "\n".join((proc.stdout + proc.stderr).strip().splitlines()[-12:])
    if tail:
        print(tail)
    if check and proc.returncode != 0:
        raise BuildError(step, f"Command failed with exit code {proc.returncode}", hint)
    return proc


# --------------------------------------------------------------------------- python discovery


def python_version(exe: str) -> tuple[int, int] | None:
    try:
        out = subprocess.run([exe, "-c", "import sys; print('%d %d' % sys.version_info[:2])"], capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
        if out.returncode == 0:
            major, minor = out.stdout.split()
            return int(major), int(minor)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def python_candidates() -> list[list[str]]:
    cands: list[list[str]] = [[sys.executable]]
    if os.name == "nt":
        for minor in (13, 12, 11):
            cands.append(["py", f"-3.{minor}"])
        cands += [["python"], ["python3"]]
    else:
        for minor in (13, 12, 11):
            cands.append([f"python3.{minor}"])
        cands += [["python3"], ["python"]]
    return cands


def find_python(explicit: str | None = None) -> list[str]:
    options = [[explicit]] if explicit else python_candidates()
    for cand in options:
        exe = cand[0]
        if len(cand) > 1:  # Windows launcher: resolve the real interpreter
            try:
                res = subprocess.run(cand + ["-c", "import sys; print(sys.executable)"], capture_output=True,
                                     text=True, encoding="utf-8", timeout=30)
                if res.returncode != 0:
                    continue
                exe = res.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                continue
        elif not (os.path.isabs(exe) and os.path.exists(exe)) and shutil.which(exe) is None:
            continue
        ver = python_version(exe)
        if ver and MIN_PY <= ver and ver[:2] <= MAX_PY:
            return [exe]
    raise BuildError("python", f"No Python {MIN_PY[0]}.{MIN_PY[1]}-{MAX_PY[0]}.{MAX_PY[1]} interpreter was found.",
                     "Install Python 3.11, 3.12 or 3.13 (python.org, your package manager, or 'uv python install 3.12') "
                     "or pass --python /path/to/python.")


# --------------------------------------------------------------------------- environment


def environment_strategies(use_uv: bool) -> list[str]:
    order = []
    if use_uv and shutil.which("uv"):
        order.append("uv")
    order += ["venv", "virtualenv", "venv-without-pip"]
    return order


def create_environment(python: str, env_dir: Path, log: Logger, use_uv: bool = True) -> tuple[Path, str]:
    """Create an isolated environment; returns its interpreter and the strategy used."""
    if env_dir.exists() and venv_python(env_dir).exists():
        log(f"Reusing build environment {env_dir}")
        return venv_python(env_dir), "existing"
    errors = []
    for strategy in environment_strategies(use_uv):
        shutil.rmtree(env_dir, ignore_errors=True)
        try:
            if strategy == "uv":
                run(["uv", "venv", "--seed", "--python", python, str(env_dir)], log, "environment")
            elif strategy == "venv":
                run([python, "-m", "venv", str(env_dir)], log, "environment")
            elif strategy == "virtualenv":
                run([python, "-m", "virtualenv", str(env_dir)], log, "environment")
            else:
                run([python, "-m", "venv", "--without-pip", str(env_dir)], log, "environment")
            if venv_python(env_dir).exists():
                log(f"Build environment created with: {strategy}")
                return venv_python(env_dir), strategy
        except BuildError as exc:
            errors.append(f"{strategy}: {exc.message}")
    raise BuildError("environment", "Could not create an isolated build environment (" + "; ".join(errors) + ").",
                     "On Arch/CachyOS install 'uv' (pacman -S uv) or 'python-virtualenv'; on Debian/Ubuntu install "
                     "'python3-venv'. The system Python is never modified by this script.")


def install_dependencies(env_python: Path, strategy: str, log: Logger, use_uv: bool = True) -> None:
    req = ROOT / "requirements-build.txt"
    hint = "Check the internet connection (dependencies are downloaded from PyPI) and the log for the failing package."
    if use_uv and shutil.which("uv"):
        run(["uv", "pip", "install", "--python", str(env_python), "-r", str(req)], log, "dependencies", hint=hint)
        return
    has_pip = subprocess.run([str(env_python), "-m", "pip", "--version"], capture_output=True).returncode == 0
    if has_pip:
        run([str(env_python), "-m", "pip", "install", "--upgrade", "pip"], log, "dependencies", check=False)
        run([str(env_python), "-m", "pip", "install", "-r", str(req)], log, "dependencies", hint=hint)
        return
    system_pip = shutil.which("pip3") or shutil.which("pip")
    if system_pip:  # pip >= 22.3 can install into another interpreter's environment
        run([system_pip, "--python", str(env_python), "install", "-r", str(req)], log, "dependencies", hint=hint)
        return
    raise BuildError("dependencies", "The build environment has no pip and no external installer is available.",
                     "Install 'uv' (recommended) or your distribution's python pip package and run the build again.")


# --------------------------------------------------------------------------- tests


@dataclass
class TestSummary:
    passed: int = 0
    skipped: int = 0
    failed: int = 0
    errors: int = 0
    ran: bool = False

    def describe(self) -> str:
        if not self.ran:
            return "Tests NOT run"
        return f"Tests: {self.passed} passed, {self.skipped} skipped, {self.failed} failed, {self.errors} errors"


def parse_junit(path: Path) -> TestSummary:
    summary = TestSummary(ran=True)
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    for suite in suites:
        tests = int(suite.get("tests", 0))
        skipped = int(suite.get("skipped", 0))
        failures = int(suite.get("failures", 0))
        errors = int(suite.get("errors", 0))
        summary.skipped += skipped
        summary.failed += failures
        summary.errors += errors
        summary.passed += tests - skipped - failures - errors
    return summary


def run_tests(env_python: Path, log: Logger, logs: Path) -> TestSummary:
    junit = logs / "junit.xml"
    env = {"QT_QPA_PLATFORM": "offscreen", "AUDIO_MASTERING_TEST_BUILD": "1"}
    proc = run([str(env_python), "-m", "pytest", "-q", "-rs", f"--junitxml={junit}"], log, "tests", env=env, check=False)
    summary = parse_junit(junit) if junit.exists() else TestSummary(ran=True, errors=1)
    log(summary.describe())
    if proc.returncode != 0 or summary.failed or summary.errors:
        raise BuildError("tests", summary.describe(), "See the test log; fix failures or pass --skip-tests to package "
                                                      "anyway (the build summary will state that tests did not run).")
    return summary


# --------------------------------------------------------------------------- packaging


def pyinstaller(env_python: Path, log: Logger, work: Path, dist: Path) -> None:
    shutil.rmtree(dist, ignore_errors=True)
    run([str(env_python), "-m", "PyInstaller", str(ROOT / "packaging" / "audio_mastering.spec"), "--noconfirm",
         "--clean", "--distpath", str(dist), "--workpath", str(work)], log, "package",
        hint="Read the PyInstaller output in the build log. Missing Qt system libraries on Linux "
             "(libEGL, libxkbcommon, fontconfig) are a common cause.")


def smoke_test(exe: Path, log: Logger) -> str:
    if not exe.exists():
        raise BuildError("smoke-test", f"Packaged executable not found: {exe}")
    env = {"QT_QPA_PLATFORM": "offscreen", "AUDIO_MASTERING_HOME": str(ROOT / "build" / "smoke-home")}
    proc = run([str(exe), "--smoke-test"], log, "smoke-test", env=env, timeout=300, check=False)
    output = proc.stdout + proc.stderr
    if proc.returncode != 0 or "SMOKE TEST PASSED" not in output:
        raise BuildError("smoke-test", "The packaged application failed its startup smoke test.",
                         "Run the executable with --smoke-test from a terminal to see the error.")
    return "passed"


def make_archive(dist: Path, out_dir: Path, tag: str, version: str, log: Logger) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / archive_name(tag, version)
    target.unlink(missing_ok=True)
    if tag.startswith("linux"):
        with tarfile.open(target, "w:gz") as tar:
            tar.add(dist / APP_NAME, arcname=f"{APP_NAME}-{version}/{APP_NAME}")
            tar.add(ROOT / "packaging" / "linux" / "install.sh", arcname=f"{APP_NAME}-{version}/install.sh")
            tar.add(ROOT / "packaging" / "linux" / "uninstall.sh", arcname=f"{APP_NAME}-{version}/uninstall.sh")
            tar.add(ROOT / "packaging" / "install-desktop-entry.sh", arcname=f"{APP_NAME}-{version}/install-desktop-entry.sh")
            tar.add(ROOT / "assets" / "icons" / "app_256.png", arcname=f"{APP_NAME}-{version}/audio-mastering.png")
            tar.add(ROOT / "README.md", arcname=f"{APP_NAME}-{version}/README.md")
    elif tag.startswith("macos"):
        app = dist / f"{APP_NAME}.app"
        if shutil.which("ditto"):
            run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(app), str(target)], log, "archive")
        else:
            _zip_dir(app, target, app.name)
    else:
        _zip_dir(dist / APP_NAME, target, APP_NAME)
    log(f"Archive: {target}")
    return target


def installer_name(tag: str, version: str) -> str | None:
    if tag.startswith("windows"):
        return f"{APP_NAME}-{version}-{tag}-setup.exe"
    if tag.startswith("macos"):
        return f"{APP_NAME}-{version}-{tag}.dmg"
    return None   # Linux: the .tar.gz contains install.sh


def find_iscc() -> str | None:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        candidate = Path(base) / "Inno Setup 6" / "ISCC.exe"
        if base and candidate.exists():
            return str(candidate)
    return None


def make_installer(dist: Path, out_dir: Path, tag: str, version: str, log: Logger) -> Path | None:
    """Windows Setup.exe (Inno Setup) or macOS .dmg. Returns None when not applicable or tooling is missing."""
    name = installer_name(tag, version)
    if name is None:
        return None
    target = out_dir / name
    target.unlink(missing_ok=True)
    if tag.startswith("windows"):
        iscc = find_iscc()
        if iscc is None:
            log("Installer skipped: Inno Setup 6 (ISCC.exe) not found. Install it from https://jrsoftware.org "
                "to also produce a Setup.exe; the portable .zip was created.")
            return None
        run([iscc, f"/DAppVersion={version}", f"/DSourceDir={dist / APP_NAME}", f"/DOutputDir={out_dir}",
             f"/DOutputName={target.stem}", str(ROOT / "packaging" / "windows" / "installer.iss")], log, "installer",
            hint="See the Inno Setup output in the build log.")
    else:
        if not shutil.which("hdiutil"):
            log("Installer skipped: hdiutil not available.")
            return None
        stage = ROOT / "build" / "dmg"
        shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        run(["ditto", str(dist / f"{APP_NAME}.app"), str(stage / f"{APP_NAME}.app")], log, "installer")
        (stage / "Applications").symlink_to("/Applications")
        run(["hdiutil", "create", "-volname", "Audio Mastering", "-srcfolder", str(stage), "-ov", "-format", "UDZO",
             str(target)], log, "installer")
        shutil.rmtree(stage, ignore_errors=True)
    log(f"Installer: {target}")
    return target


def _zip_dir(folder: Path, target: Path, arc_root: str) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(folder.rglob("*")):
            zf.write(path, Path(arc_root) / path.relative_to(folder))


def write_checksum(path: Path) -> Path:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    out = path.with_name(path.name + ".sha256")
    out.write_text(f"{digest.hexdigest()}  {path.name}\n", encoding="utf-8")
    return out


# --------------------------------------------------------------------------- main


def plan(args) -> list[str]:
    tag = platform_tag()
    steps = [f"Platform: {tag}", "Find Python 3.11-3.13",
             f"Create environment in build/env-{tag} using: {', '.join(environment_strategies(not args.no_uv))}",
             "Install requirements-build.txt",
             "Run tests (pytest, junit summary)" if not args.skip_tests else "Skip tests (will be reported)",
             "PyInstaller packaging/audio_mastering.spec", "Packaged startup smoke test",
             f"Archive dist-release/{archive_name(tag, read_version())} + .sha256",
             f"Installer: {installer_name(tag, read_version()) or 'none (Linux archive includes install.sh)'}"]
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--python", help="interpreter to build with")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--skip-smoke-test", action="store_true")
    parser.add_argument("--no-uv", action="store_true", help="do not use uv even if installed")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    parser.add_argument("--fresh", action="store_true", help="recreate the build environment")
    parser.add_argument("--no-installer", action="store_true", help="skip the Setup.exe / .dmg step")
    args = parser.parse_args(argv)

    if args.dry_run:
        for i, step in enumerate(plan(args), 1):
            print(f"{i}. {step}")
        return 0
    tag = platform_tag()
    version = read_version()
    logs = ROOT / "build" / "logs"
    log = Logger(logs / f"build-{tag}-{time.strftime('%Y%m%d-%H%M%S')}.log")
    started = time.time()
    status = {"tests": "not run", "smoke test": "not run"}
    try:
        log(f"== Building {APP_NAME} {version} for {tag} ==")
        log(f"Build script interpreter: {sys.executable} ({platform.python_version()})")
        python = find_python(args.python)[0]
        log(f"Using Python: {python} {python_version(python)}")
        env_dir = ROOT / "build" / f"env-{tag}"
        if args.fresh:
            shutil.rmtree(env_dir, ignore_errors=True)
        env_python, strategy = create_environment(python, env_dir, log, not args.no_uv)
        install_dependencies(env_python, strategy, log, not args.no_uv)
        if args.skip_tests:
            log("Tests skipped by request (--skip-tests).")
        else:
            status["tests"] = run_tests(env_python, log, logs).describe().replace("Tests: ", "")
        pyinstaller(env_python, log, ROOT / "build" / "pyinstaller", ROOT / "dist")
        exe = packaged_executable(ROOT / "dist")
        if args.skip_smoke_test:
            status["smoke test"] = "skipped by request"
        else:
            status["smoke test"] = smoke_test(exe, log)
        archive = make_archive(ROOT / "dist", ROOT / "dist-release", tag, version, log)
        checksum = write_checksum(archive)
        installer = None if args.no_installer else make_installer(ROOT / "dist", ROOT / "dist-release", tag, version, log)
        if installer is not None:
            log(f"Installer checksum: {write_checksum(installer).read_text(encoding='utf-8').strip()}")
        log("")
        log("== BUILD SUCCEEDED ==")
        log(f"Archive:   {archive}")
        log(f"Checksum:  {checksum.read_text(encoding='utf-8').strip()}")
        for k, v in status.items():
            log(f"{k.capitalize()}: {v}")
        log(f"Log:       {log.path}")
        log(f"Duration:  {time.time() - started:.0f} s")
        return 0
    except BuildError as exc:
        log("")
        log(f"== BUILD FAILED at step '{exc.step}' ==")
        log(exc.message)
        if exc.hint:
            log(f"Hint: {exc.hint}")
        for k, v in status.items():
            log(f"{k.capitalize()}: {v}")
        log(f"Full log: {log.path}")
        return 1
    finally:
        log.close()


if __name__ == "__main__":
    sys.exit(main())
