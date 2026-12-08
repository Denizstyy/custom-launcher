# PyInstaller tanımı.
#   pyinstaller packaging/custom-launcher.spec --noconfirm
# Windows / Linux: tek dosyalık, konsolsuz CustomLauncher(.exe)
# macOS          : "Custom Launcher.app" paketi (onedir; elle derleme — resmi .dmg artık yayınlanmıyor)
# (Her paket yalnızca kendi işletim sisteminde üretilebilir; GitHub Actions bunu otomatik yapar.)
# -*- mode: python ; coding: utf-8 -*-
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

datas = [
    (os.path.join(ROOT, "assets"), "assets"),
    (os.path.join(ROOT, "config", "apps.example.json"), "config"),
    (os.path.join(ROOT, "config", "settings.example.json"), "config"),
    (os.path.join(ROOT, "config", "apps.example.en.json"), "config"),
    (os.path.join(ROOT, "config", "settings.example.en.json"), "config"),
    (os.path.join(ROOT, "scripts", "ornek_hazirlik.ps1"), "scripts"),
    (os.path.join(ROOT, "scripts", "ornek_hazirlik.sh"), "scripts"),
]

# Kullanılmayan büyük Qt modüllerini dışarıda bırak (exe boyutunu ciddi küçültür)
excludes = [
    "tkinter", "unittest", "pydoc",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuick3D", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql",
    "PySide6.QtTest", "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSpatialAudio",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtStateMachine", "PySide6.QtTextToSpeech",
]

a = Analysis(
    [os.path.join(SPECPATH, "entry.py")],
    pathex=[os.path.join(ROOT, "src")],
    datas=datas,
    hiddenimports=["launcher.ui.app", "launcher.cli", "PySide6.QtSvg"],
    excludes=excludes,
    noarchive=False,
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    sys.path.insert(0, os.path.join(ROOT, "src"))
    from launcher import __version__

    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="CustomLauncher",
        console=False,
        upx=False,
    )
    coll = COLLECT(exe, a.binaries, a.datas, name="CustomLauncher", upx=False)
    app = BUNDLE(
        coll,
        name="Custom Launcher.app",
        icon=os.path.join(ROOT, "assets", "icons", "app.png"),  # Pillow ile .icns'e çevrilir
        bundle_identifier="io.github.denizsty.CustomLauncher",
        version=__version__,
        info_plist={
            "CFBundleDisplayName": "Custom Launcher",
            "CFBundleShortVersionString": __version__,
            "LSApplicationCategoryType": "public.app-category.utilities",
            "LSMinimumSystemVersion": "11.0",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,   # koyu tema
            "NSAppleEventsUsageDescription": "Uygulamaları kapatmak için (Durdur) / To quit apps (Stop).",
        },
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="CustomLauncher",
        console=False,
        icon=os.path.join(ROOT, "assets", "icons", "app.ico"),
        upx=False,
        version=os.path.join(SPECPATH, "version_info.txt") if sys.platform.startswith("win") else None,
    )
