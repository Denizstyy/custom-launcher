"""Oyun kayıtlarını (save) yedekleme / geri yükleme ve zamanlanmış başlatma kuralları."""

from __future__ import annotations

import os
import shutil
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from ..i18n import _
from .errors import LauncherError
from .models import AppItem
from .platform import PathResolver

KEEP_SAVE_BACKUPS = 15


@dataclass
class SaveBackup:
    path: Path
    when: datetime
    size: int


def _resolve_saves(item: AppItem, resolver: PathResolver) -> list[Path]:
    out = []
    for raw in item.saves:
        try:
            out.append(Path(resolver.expand_path(raw)))
        except LauncherError:
            continue
    return out


def resolve_mirror(raw: str, resolver: PathResolver) -> Path | None:
    """settings.json → save_mirror ("${OYUNLAR}/Kayıtlar", "~/Dropbox/Kayıtlar"…) → klasör ya da None."""
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        path = Path(os.path.expanduser(resolver.expand_path(raw)))
    except Exception:  # noqa: BLE001 — bağlı olmayan disk vb.
        return None
    return path if path.is_absolute() else None


def _prune(folder: Path) -> None:
    for old in sorted(folder.glob("*.zip"), key=lambda p: p.stat().st_mtime)[:-KEEP_SAVE_BACKUPS]:
        old.unlink(missing_ok=True)


def mirror_backup(backup: Path, item_id: str, mirror: Path) -> Path:
    """Yedeği ayna klasöre (bulut klasörü / iki işletim sisteminin ortak diski) kopyalar."""
    target_dir = mirror / item_id
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / backup.name
    tmp = target.with_suffix(".part")
    shutil.copy2(backup, tmp)
    os.replace(tmp, target)
    _prune(target_dir)
    return target


def backup_saves(item: AppItem, resolver: PathResolver, data_dir: Path, mirror: Path | None = None) -> Path:
    """Öğenin kayıt klasörlerini zaman damgalı bir zip'e yedekler (son 15 tutulur).

    mirror verilirse yedeğin bir kopyası oraya da konur (kopyalama hatası yedeği bozmaz).
    """
    folders = [p for p in _resolve_saves(item, resolver) if p.exists()]
    if not folders:
        raise LauncherError(_("Kayıt klasörü bulunamadı", "Save folder not found"),
                            "\n".join(item.saves) or "-",
                            _("Editörde 'Kayıt klasörleri' alanını kontrol edin.", "Check 'Save folders' in the editor."),
                            code="no_saves")
    target_dir = data_dir / "save-backups" / item.id
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = target_dir / f"{stamp}.zip"
    n = 2
    while target.exists():  # aynı saniyedeki ikinci yedek öncekinin üzerine yazmasın
        target = target_dir / f"{stamp}-{n}.zip"
        n += 1
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, folder in enumerate(folders):
            root_name = f"{idx}"  # zip içinde her kayıt klasörü numaralı kökte durur
            zf.writestr(f"{root_name}/.source", str(folder))
            if folder.is_file():
                zf.write(folder, f"{root_name}/{folder.name}")
                continue
            for path in folder.rglob("*"):
                if path.is_file():
                    zf.write(path, f"{root_name}/{path.relative_to(folder).as_posix()}")
    _prune(target_dir)
    if mirror is not None:
        try:
            mirror_backup(target, item.id, mirror)
        except OSError:
            pass
    return target


def list_save_backups(item_id: str, data_dir: Path, mirror: Path | None = None) -> list[SaveBackup]:
    """Yerel ve (varsa) ayna klasördeki yedekler, yeniden eskiye. Aynı adlı yedek bir kez listelenir."""
    out: dict[str, SaveBackup] = {}
    folders = [data_dir / "save-backups" / item_id] + ([mirror / item_id] if mirror is not None else [])
    for folder in folders:
        try:
            files = list(folder.glob("*.zip"))
        except OSError:
            continue
        for p in files:
            if p.name in out:
                continue
            try:
                out[p.name] = SaveBackup(p, datetime.strptime(p.stem[:15], "%Y%m%d-%H%M%S"), p.stat().st_size)
            except (ValueError, OSError):
                continue
    return sorted(out.values(), key=lambda b: (b.when, b.path.name), reverse=True)


def restore_saves(item: AppItem, resolver: PathResolver, data_dir: Path, backup: Path) -> int:
    """Yedeği geri yükler; önce mevcut kayıtların yedeğini alır. Geri yüklenen dosya sayısı."""
    try:
        backup_saves(item, resolver, data_dir)  # geri yüklemeden önce güvenlik yedeği
    except LauncherError:
        pass
    count = 0
    with zipfile.ZipFile(backup) as zf:
        roots: dict[str, Path] = {}
        for name in zf.namelist():
            if name.endswith("/.source"):
                roots[name.split("/", 1)[0]] = Path(zf.read(name).decode())
        for name in zf.namelist():
            root, _sep, rel = name.partition("/")
            if not rel or rel == ".source" or root not in roots:
                continue
            source = roots[root]
            # Kaynak tek bir dosyaysa onun klasörüne, klasörse klasörün içine yazılır
            base = source.parent if source.is_file() else source
            dest = base / rel
            # Zip içinden hedef klasör dışına yazmayı engelle (../ ile yol kaçırma)
            if os.path.commonpath([str(dest.resolve()), str(base.resolve())]) != str(base.resolve()):
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(name) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            count += 1
    return count


# --------------------------------------------------------------------------- #
# Zamanlama
# --------------------------------------------------------------------------- #
def due_actions(items: list[AppItem], now: datetime) -> list[tuple[str, str]]:
    """Bu dakikada çalışması gereken (öğe kimliği, 'start'|'stop') listesi.

    days: 0 = Pazartesi … 6 = Pazar; boşsa her gün.
    """
    hhmm = now.strftime("%H:%M")
    out = []
    for item in items:
        for rule in item.schedule:
            days = rule.get("days") or list(range(7))
            if rule.get("time") == hhmm and now.weekday() in days:
                out.append((item.id, rule.get("action", "start")))
    return out


# Genel zamanlayıcı (settings.json → "schedules"): grup başlat/durdur, uyku, kapatma
RULE_ACTIONS = ("start", "stop", "start_group", "stop_group", "sleep", "shutdown")


def due_rules(rules: list[dict], now: datetime) -> list[tuple[str, str]]:
    """Bu dakikada çalışması gereken (eylem, hedef) listesi. Kapalı ("enabled": false) kurallar atlanır."""
    hhmm = now.strftime("%H:%M")
    out = []
    for rule in rules or []:
        if not isinstance(rule, dict) or rule.get("enabled") is False:
            continue
        action = rule.get("action")
        days = rule.get("days") or list(range(7))
        if action in RULE_ACTIONS and rule.get("time") == hhmm and now.weekday() in days:
            out.append((action, str(rule.get("target") or "")))
    return out
