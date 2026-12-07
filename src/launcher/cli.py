"""Komut satırı modu: arayüz olmadan doğrulama, listeleme ve çalıştırma."""

from __future__ import annotations

import sys
from pathlib import Path

from .context import AppContext
from .core.errors import LauncherError
from .core.models import CATEGORY_ICONS, OS_LABELS, Status, category_label
from .core.runner import RunnerCallbacks
from .i18n import _

_STATUS_MARK = {
    Status.READY: "✔",
    Status.RUNNING: "▶",
    Status.MISSING: "✘",
    Status.UNMOUNTED: "⏏",
    Status.NO_PROFILE: "–",
    Status.ERROR: "!",
}


def cmd_check(root: Path, app_dir: Path) -> int:
    """Yapılandırmayı doğrular, sürücü ve öğe durumlarını yazdırır."""
    ctx = AppContext(root, app_dir=app_dir)
    report = ctx.last_report
    print(_("Aktif işletim sistemi: {o}", "Active OS            : {o}", o=OS_LABELS[ctx.os_name]))
    print(_("Yapılandırma dizini  : {d}", "Config directory     : {d}", d=root / "config"))
    print(_("Yapılandırma kaynağı : {s}  ({n} geçerli öğe)\n", "Config source        : {s}  ({n} valid items)\n",
            s=report.apps.source, n=len(ctx.items)))
    if ctx.settings.drives:
        print(_("Sürücüler:", "Drives:"))
        for ds in ctx.drive_statuses():
            print(f"  {'✔' if ds.mounted else '✘'} {ds.message}")
        print()
    print(_("Öğeler:", "Items:"))
    for item in ctx.items:
        res = ctx.check(item)
        icon = CATEGORY_ICONS.get(item.category, "")
        print(f"  {_STATUS_MARK.get(res.status, '?')} {icon} {item.name:<28} [{res.status.label}]")
        if res.status != Status.READY:
            for line in res.message.splitlines():
                print(f"        {line}")
        for w in res.warnings:
            print(f"        ⚠ {w}")
    for w in report.warnings:
        print(f"\n⚠ {w}")
    if report.errors:
        print(_("\nHatalar:", "\nErrors:"))
        for e in report.errors:
            print(f"  ✘ {e}")
        return 1
    return 0


def cmd_run(root: Path, app_dir: Path, item_id: str, dry_run: bool, assume_yes: bool) -> int:
    """Tek bir öğeyi terminalden çalıştırır, çıktısını canlı yazdırır."""
    exit_holder: dict[str, int | None] = {"rc": None}

    def on_output(_id: str, stream: str, text: str) -> None:
        prefix = {"stderr": "[stderr] ", "error": _("[HATA] ", "[ERROR] "), "info": "» "}.get(stream, "")
        print(f"{prefix}{text}", file=sys.stderr if stream in ("stderr", "error") else sys.stdout, flush=True)

    def on_finished(_id: str, rc: int | None, _rt: float) -> None:
        exit_holder["rc"] = rc

    ctx = AppContext(root, RunnerCallbacks(on_output=on_output, on_finished=on_finished), app_dir=app_dir)
    item = ctx.items_by_id.get(item_id)
    if item is None:
        print(_("'{i}' kimlikli öğe bulunamadı. Mevcut: {a}", "No item with id '{i}'. Available: {a}",
                i=item_id, a=", ".join(ctx.items_by_id) or "-"), file=sys.stderr)
        return 2
    check = ctx.check(item)
    try:
        plan = ctx.plan(item)
    except LauncherError as exc:
        print(exc.full_text(), file=sys.stderr)
        return 2

    if dry_run or ctx.settings.dry_run:
        print(_("DRY-RUN — hiçbir şey çalıştırılmayacak.\n", "DRY-RUN — nothing will be executed.\n"))
        print(plan.describe())
        if not check.ok:
            print(_("\nDurum: {s}\n{m}", "\nStatus: {s}\n{m}", s=check.status.label, m=check.message))
        return 0
    if not check.ok:
        print(_("Başlatılamaz — {s}:\n{m}", "Cannot launch — {s}:\n{m}", s=check.status.label, m=check.message),
              file=sys.stderr)
        return 3
    if plan.findings and ctx.settings.confirm_dangerous and not assume_yes:
        print(plan.describe())
        if not sys.stdin.isatty():
            print(_("\nTehlikeli komut içeriyor; onay için --yes kullanın.",
                    "\nContains dangerous commands; use --yes to confirm."), file=sys.stderr)
            return 4
        answer = input(_("\nTehlikeli komutlar var. Yine de çalıştırılsın mı? [e/H] ",
                         "\nThere are dangerous commands. Run anyway? [y/N] ")).strip().lower()
        if answer not in ("e", "evet", "y", "yes"):
            print(_("İptal edildi.", "Cancelled."))
            return 4

    thread = ctx.runner.launch(plan)
    try:
        thread.join()
    except KeyboardInterrupt:
        print(_("\nDurduruluyor…", "\nStopping…"))
        ctx.runner.stop(item_id)
        thread.join()
    rc = exit_holder["rc"]
    return 1 if rc is None else (0 if rc == 0 else 1)


def cmd_update(app_dir: Path) -> int:
    """Terminalden güncelleme: son sürümü denetler, mümkünse kurar."""
    from . import __version__
    from .core import updater

    print(_("Mevcut sürüm: v{v}", "Current version: v{v}", v=__version__))
    try:
        info = updater.fetch_latest()
    except LauncherError as err:
        print(err.full_text(), file=sys.stderr)
        return 1
    if not updater.is_newer(info.version):
        print(_("Güncel: en son sürüm v{v}.", "Up to date: latest version is v{v}.", v=info.version))
        return 0
    print(_("Yeni sürüm: v{v}  →  {u}", "New version: v{v}  →  {u}", v=info.version, u=info.url))
    mode = updater.install_mode(app_dir)
    try:
        if mode == "git":
            print(_("git ile güncelleniyor…", "Updating with git…"))
            print(updater.update_git(app_dir, info.tag))
        elif mode == "exe":
            updater.update_exe(info, lambda d, t: print(f"\r{d * 100 // max(t, 1)}%", end="", flush=True))
            print()
        else:
            print(_("Bu kurulum kendini güncelleyemiyor. İndirin: {u}", "This installation can't update itself. Download: {u}",
                    u=updater.RELEASES_URL))
            return 1
    except LauncherError as err:
        print(err.full_text(), file=sys.stderr)
        return 1
    print(_("✔ v{v} kuruldu. Launcher'ı yeniden açın.", "✔ v{v} installed. Restart the launcher.", v=info.version))
    return 0


def cmd_reboot_other(root: Path, app_dir: Path, assume_yes: bool) -> int:
    """Terminalden diğer işletim sistemine yeniden başlatma (yalnızca bir sonraki açılış)."""
    import subprocess

    from .core import bootswitch

    ctx = AppContext(root, app_dir=app_dir)
    target = ctx.settings.reboot_target
    if ctx.os_name == "macos":
        print(_("macOS'te diğer işletim sistemine geçiş desteklenmiyor (Başlangıç Diski: Sistem Ayarları → Genel).",
                "Switching OS is not supported on macOS (use System Settings → General → Startup Disk)."),
              file=sys.stderr)
        return 1
    try:
        if ctx.os_name == "linux":
            entry = bootswitch.find_windows_entry(target)
            print(_("Hedef: Boot{i} — {l}", "Target: Boot{i} — {l}", i=entry.entry_id, l=entry.label))
            cmd = bootswitch.linux_reboot_command(entry)
        else:
            script, err_file = bootswitch.windows_reboot_script(target)
            cmd = bootswitch.windows_reboot_command(script)
    except LauncherError as err:
        print(err.full_text(), file=sys.stderr)
        return 1
    if not assume_yes:
        answer = input(_("Bilgisayar şimdi yeniden başlatılacak. Devam? [e/H] ",
                         "The computer will restart now. Continue? [y/N] ")).strip().lower()
        if answer not in ("e", "evet", "y", "yes"):
            print(_("İptal edildi.", "Cancelled."))
            return 4
    rc = subprocess.run(cmd).returncode
    if rc != 0 and ctx.os_name == "windows":
        err = bootswitch.explain_windows_result(rc, err_file)
        if err:
            print(err.full_text(), file=sys.stderr)
    return 0 if rc == 0 else 1


def cmd_list(root: Path, app_dir: Path) -> int:
    ctx = AppContext(root, app_dir=app_dir)
    for item in ctx.items:
        star = "★" if item.favorite else " "
        profiles = "/".join(item.profiles)
        print(f"{star} {item.id:<24} {category_label(item.category):<8} {profiles:<14} {item.name}")
    return 0
