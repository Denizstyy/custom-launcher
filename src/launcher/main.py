"""Komut satırı argümanlarını işler; dili seçer; GUI veya CLI modunu başlatır."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from launcher import __version__
from launcher.i18n import LANGUAGES, _, resolve_language, set_language
from launcher.logging_setup import setup_logging
from launcher.paths import APP_DIR, bootstrap, resolve_root


def _ensure_std_streams() -> None:
    """Konsolsuz (windowed) exe'de sys.stdout/stderr None olur; print ve logging çökmesin."""
    import os

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115


def _language_setting(root: Path) -> str | None:
    """settings.json'daki 'language' değerini (varsa) hızlıca okur."""
    try:
        data = json.loads((root / "config" / "settings.json").read_text(encoding="utf-8-sig"))
        return data.get("language") if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def main() -> int:
    _ensure_std_streams()

    # 1) Dil: --lang > settings.json > sistem dili. Yardım metinleri de buna göre çıksın diye önce okunur.
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", choices=LANGUAGES)
    pre.add_argument("--root", type=Path, default=None)
    early, _rest = pre.parse_known_args()
    root = resolve_root(early.root)
    set_language(early.lang or resolve_language(_language_setting(root)))

    # 2) Asıl argümanlar
    parser = argparse.ArgumentParser(
        description=_("Custom Launcher — dual-boot uygulama başlatıcı", "Custom Launcher — dual-boot app launcher"))
    parser.add_argument("--dry-run", action="store_true",
                        help=_("Sadece ne çalışacağını göster, çalıştırma", "Only show what would run; run nothing"))
    parser.add_argument("--check", action="store_true",
                        help=_("Yapılandırmayı ve yolları doğrula", "Validate the configuration and paths"))
    parser.add_argument("--list", action="store_true", help=_("Öğeleri listele", "List items"))
    parser.add_argument("--run", metavar="ID", help=_("Belirtilen öğeyi terminalden çalıştır", "Run the given item from the terminal"))
    parser.add_argument("--yes", action="store_true",
                        help=_("Tehlikeli komut onayını atla (--run ile)", "Skip the dangerous-command prompt (with --run)"))
    parser.add_argument("--where", action="store_true", help=_("Yapılandırma dizinini yazdır", "Print the configuration directory"))
    parser.add_argument("--root", type=Path, default=None,
                        help=_("Yapılandırma kök dizini (config/ ve data/ burada). Varsayılan: kullanıcı dizini",
                               "Configuration root (holds config/ and data/). Default: user directory"))
    parser.add_argument("--quick", action="store_true",
                        help=_("Hızlı başlatıcıyı aç (sistem kısayoluna atayın)", "Open the quick launcher (bind it to a system shortcut)"))
    parser.add_argument("--overlay", action="store_true",
                        help=_("Oyun içi paneli aç / kapat (sistem kısayoluna atayın)", "Toggle the in-game panel (bind it to a system shortcut)"))
    parser.add_argument("--clip", action="store_true",
                        help=_("Son 30 saniyeyi kaydet (sistem kısayoluna atayın)", "Save the last 30 seconds (bind it to a system shortcut)"))
    parser.add_argument("--minimized", action="store_true",
                        help=_("Pencereyi açmadan sistem tepsisinde başla (otomatik başlatma için)",
                               "Start in the system tray without opening the window (for autostart)"))
    parser.add_argument("--bigscreen", action="store_true",
                        help=_("Büyük ekran (TV / oyun kolu) modunda aç", "Open in big screen (TV / gamepad) mode"))
    parser.add_argument("--reboot-other", action="store_true",
                        help=_("Diğer işletim sistemine yeniden başlat", "Reboot into the other operating system"))
    parser.add_argument("--update", action="store_true",
                        help=_("Yeni sürümü denetle ve kur", "Check for and install a new version"))
    parser.add_argument("--lang", choices=LANGUAGES, help=_("Arayüz dili (tr/en)", "Interface language (tr/en)"))
    parser.add_argument("-v", "--verbose", action="store_true", help=_("Ayrıntılı konsol logu", "Verbose console logging"))
    parser.add_argument("--version", action="version", version=f"Custom Launcher {__version__}")
    args = parser.parse_args()

    notes = bootstrap(root)
    setup_logging(root / "data", verbose=args.verbose)
    for note in notes:
        print(note, file=sys.stderr)

    if args.where:
        print(root)
        return 0
    if args.reboot_other:
        from launcher import cli

        return cli.cmd_reboot_other(root, APP_DIR, args.yes)
    if args.update:
        from launcher import cli

        return cli.cmd_update(APP_DIR)
    if args.check or args.list or args.run:
        from launcher import cli

        if args.check:
            return cli.cmd_check(root, APP_DIR)
        if args.list:
            return cli.cmd_list(root, APP_DIR)
        return cli.cmd_run(root, APP_DIR, args.run, args.dry_run, args.yes)

    try:
        from launcher.ui.app import run_gui
    except ImportError as exc:
        print(_("Arayüz başlatılamadı: PySide6 bulunamadı ({e}).\nKurulum: pip install PySide6   (veya install.sh / install.ps1)",
                "Could not start the GUI: PySide6 not found ({e}).\nInstall: pip install PySide6   (or install.sh / install.ps1)",
                e=exc), file=sys.stderr)
        return 1
    return run_gui(root, APP_DIR, dry_run=args.dry_run, quick=args.quick, minimized=args.minimized,
                   bigscreen=args.bigscreen, action="overlay" if args.overlay else "clip" if args.clip else None)
