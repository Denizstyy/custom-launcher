"""Uygulama dizini (kod + assets) ile kullanıcı dizininin (config + data) ayrımı.

- APP_DIR : Kod, tema, ikonlar ve örnek yapılandırma. PyInstaller ile paketlendiyse
            geçici açma dizini (sys._MEIPASS), değilse repo kökü.
- Kullanıcı kökü (config/ ve data/ burada):
    1. --root ile verilen dizin
    2. CUSTOM_LAUNCHER_HOME ortam değişkeni
    3. Taşınabilir/geliştirici modu: APP_DIR/config/apps.json varsa APP_DIR
    4. Linux: $XDG_CONFIG_HOME/custom-launcher (varsayılan ~/.config/custom-launcher)
       Windows: %APPDATA%\\CustomLauncher
       macOS  : ~/Library/Application Support/CustomLauncher
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def user_root() -> Path:
    env = os.environ.get("CUSTOM_LAUNCHER_HOME")
    if env:
        return Path(env).expanduser()
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "CustomLauncher"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "CustomLauncher"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "custom-launcher"


# Ortak diskteki yapılandırma bağlanamadığında (ör. USB takılı değil) gösterilecek uyarı
LOCATION_WARNING: str | None = None


def location_pointer() -> Path:
    """Yapılandırma başka bir klasöre (ör. ortak NTFS disk) taşındıysa yerini tutan dosya."""
    return user_root() / "location.json"


def resolve_root(cli_root: Path | None) -> Path:
    global LOCATION_WARNING
    if cli_root is not None:
        return cli_root.expanduser().resolve()
    if os.environ.get("CUSTOM_LAUNCHER_HOME"):
        return user_root()
    if not FROZEN and (APP_DIR / "config" / "apps.json").exists():
        return APP_DIR  # taşınabilir / geliştirici modu
    pointer = location_pointer()
    if pointer.is_file():
        try:
            target = Path(json.loads(pointer.read_text(encoding="utf-8"))["root"]).expanduser()
        except (OSError, ValueError, KeyError, TypeError):
            target = None
        if target is not None and (target / "config").is_dir():
            return target
        if target is not None:
            from .i18n import _

            LOCATION_WARNING = _("Ortak yapılandırma klasörüne ulaşılamıyor ({p}); yerel kopya kullanılıyor.",
                                 "Shared configuration folder is not reachable ({p}); using the local copy.", p=target)
    return user_root()


def example_config() -> Path:
    return APP_DIR / "config" / "apps.example.json"


def bootstrap(root: Path) -> list[str]:
    """İlk çalıştırmada kullanıcı dizinini hazırlar; yapılanları döndürür."""
    notes: list[str] = []
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "data" / "logs").mkdir(parents=True, exist_ok=True)
    if root == APP_DIR:
        return notes
    from .i18n import _, get_language

    for name in ("apps", "settings"):
        target = root / "config" / f"{name}.json"
        # Aktif dil İngilizceyse önce İngilizce örnek (apps.example.en.json) kullanılır.
        candidates = [APP_DIR / "config" / f"{name}.example.{get_language()}.json",
                      APP_DIR / "config" / f"{name}.example.json"]
        source = next((c for c in candidates if c.exists()), None)
        if not target.exists() and source is not None:
            shutil.copy2(source, target)
            notes.append(_("İlk çalıştırma: örnek {n}.json oluşturuldu → {t}",
                           "First run: created example {n}.json → {t}", n=name, t=target))
    return notes
