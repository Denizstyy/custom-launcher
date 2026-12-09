"""Qt uygulamasını başlatır; tek örnek (single instance) olarak çalışır.

Launcher zaten açıksa yeni çalıştırma, mevcut örneğe "show" veya "quick" mesajı gönderip
kapanır. Böylece `custom-launcher --quick` bir sistem kısayoluna atanarak hızlı başlatıcı
anında açılabilir. Normal açılışta önce animasyonlu açılış ekranı gösterilir.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from .. import APP_NAME
from .. import strings as T
from .main_window import MainWindow
from .single_instance import InstanceServer, send_to_running
from .splash import SplashScreen
from .theme import apply_theme, resolve_theme


def _early_settings(root: Path) -> dict:
    """Pencere kurulmadan önce gereken ayarlar (tema, animasyon) — hatada varsayılanlar."""
    try:
        data = json.loads((root / "config" / "settings.json").read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def run_gui(root: Path, app_dir: Path, dry_run: bool = False, quick: bool = False, minimized: bool = False,
            bigscreen: bool = False, action: str | None = None) -> int:
    QApplication.setApplicationName(APP_NAME)
    # Wayland app-id → .desktop eşleşmesi (Flatpak'ta uygulama kimliği kullanılır)
    QApplication.setDesktopFileName(os.environ.get("FLATPAK_ID") or "custom-launcher")
    app = QApplication.instance() or QApplication(sys.argv)
    if send_to_running(action or ("quick" if quick else "bigscreen" if bigscreen else "show")):
        return 0  # zaten açık; mevcut pencere öne getirildi

    app.setQuitOnLastWindowClosed(False)  # pencere tepsiye küçülünce uygulama kapanmasın
    icon = app_dir / "assets" / "icons" / "app.svg"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))

    early = _early_settings(root)
    theme = early.get("theme", "dark")
    apply_theme(app, app_dir, theme, early.get("accent", "purple"), float(early.get("font_scale", 1.0)))
    animate = bool(early.get("animations", True)) and not quick and not minimized and not bigscreen and not action

    splash = None
    if animate:
        splash = SplashScreen(str(icon) if icon.exists() else None, dark=resolve_theme(theme) == "dark")
        splash.start()
        splash.set_status(T.SPLASH_LOADING)

    win = MainWindow(root, dry_run=dry_run, app_dir=app_dir)
    st = win.ctx.settings
    if st.theme != theme:
        apply_theme(app, app_dir, st.theme, st.accent, st.font_scale)
    win._instance_server = InstanceServer(win.handle_instance_message, win)

    if quick:
        win.open_quick()
    elif bigscreen:
        win.open_bigscreen()
    elif minimized and win.tray is not None:
        pass  # yalnızca tepside çalış; tepsi simgesine tıklayınca pencere açılır
    elif splash is not None:
        splash.set_status(T.SPLASH_READY)
        splash.finish(win.show_animated)
    else:
        win.show()
    return app.exec()
