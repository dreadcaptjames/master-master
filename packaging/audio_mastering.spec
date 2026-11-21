# -*- mode: python ; coding: utf-8 -*-
# PyInstaller specification. Build with:  python -m PyInstaller packaging/audio_mastering.spec
# PyInstaller does not cross-compile: build on each target operating system.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).resolve().parent
APP_NAME = "AudioMastering"
ICONS = ROOT / "assets" / "icons"

if sys.platform == "win32":
    icon = str(ICONS / "app.ico")
elif sys.platform == "darwin":
    icon = str(ICONS / "app.icns")
else:
    icon = str(ICONS / "app_256.png")

datas = [
    (str(ROOT / "assets" / "themes"), "assets/themes"),
    (str(ROOT / "assets" / "icons"), "assets/icons"),
    (str(ROOT / "assets" / "ffmpeg_sources.json"), "assets"),
]
datas += collect_data_files("soundfile")
datas += collect_data_files("pyloudnorm")
binaries = collect_dynamic_libs("soundfile")

excludes = [
    "tkinter", "matplotlib", "IPython", "pytest",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.Qt3DCore",
    "PySide6.Qt3DRender", "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtBluetooth",
    "PySide6.QtPositioning", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest",
]

a = Analysis(
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=["audio_mastering.gui", "audio_mastering.gui.app", "pyloudnorm", "miniaudio", "_cffi_backend",
                   "scipy.signal", "scipy.ndimage", "scipy.special._cdflib"],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,
    icon=icon,
    disable_windowed_traceback=False,
    argv_emulation=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=icon,
        bundle_identifier="org.audiomastering.desktop",
        info_plist={
            "CFBundleName": "Audio Mastering",
            "CFBundleDisplayName": "Audio Mastering",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1.0.0",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "Audio",
                "CFBundleTypeRole": "Viewer",
                "LSItemContentTypes": ["public.audio"],
            }],
        },
    )
