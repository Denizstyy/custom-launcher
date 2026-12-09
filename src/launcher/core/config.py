"""apps.json / settings.json yükleme, doğrulama, yedekleme ve güvenli yazma.

Dayanıklılık stratejisi:
  1. apps.json okunur ve doğrulanır. Tamamen geçerliyse apps.json.bak
     ("son sağlam sürüm") güncellenir.
  2. JSON bozuk veya kök yapı hatalıysa apps.json.bak kullanılır.
  3. Yedek de yoksa/bozuksa apps.example.json kullanılır.
  4. Yedekten/örnekten yüklendiğinde yapılandırma SALT-OKUNUR kabul edilir;
     böylece kullanıcının bozuk dosyası üzerine yazılıp emeği kaybolmaz.
  5. Tek tek hatalı öğeler atlanır, geri kalanlar yüklenir.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import unicodedata
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..i18n import _
from .errors import ConfigError
from .models import AppItem, Group, Settings
from .schema import APPS_ROOT_SCHEMA, GROUP_SCHEMA, ITEM_SCHEMA, SETTINGS_SCHEMA, validate

DEFAULT_SETTINGS: dict[str, Any] = {
    "drives": {},
    "command_timeout": 60,
    "stop_grace_seconds": 5,
    "confirm_dangerous": True,
    "dry_run": False,
    "recent_limit": 8,
    "editor": "",
    "log_max_lines": 5000,
    "status_refresh_seconds": 5,
    "shell_linux": "/bin/bash",
    "hide_unsupported": True,
    "language": "auto",
    "check_updates": True,
    "auto_update": True,
    "theme": "dark",
    "view": "grid",
    "sort": "favorites",
    "minimize_to_tray": True,
    "remote_enabled": False,
    "remote_port": 47800,
    "vr_runtime": "auto",
    "vr_headset_warning": True,
    "dual_boot": "auto",
    "reboot_target": "",
    "animations": True,
    "notifications": True,
    "steamgriddb_api_key": "",
    "disk_warn_percent": 10,
    "card_scale": 1.0,
    "font_scale": 1.0,
    "accent": "purple",
    "detect_external": True,
    "protondb": True,
    "gamepad": True,
    "discord_presence": False,
    "discord_client_id": "",
    "plugins_enabled": False,
}

# json modülünün hata mesajlarının daha anlaşılır karşılıkları: (Türkçe, İngilizce)
_JSON_MSGS = {
    "Expecting ',' delimiter": ("virgül (',') eksik", "missing comma (',')"),
    "Expecting ':' delimiter": ("iki nokta (':') eksik", "missing colon (':')"),
    "Expecting property name enclosed in double quotes": (
        "alan adı çift tırnak içinde olmalı (son öğeden sonra fazladan virgül olabilir)",
        "field names must be in double quotes (there may be a trailing comma after the last item)",
    ),
    "Expecting value": ("değer bekleniyordu (boş dosya veya fazladan virgül olabilir)",
                        "expected a value (empty file or a trailing comma?)"),
    "Extra data": ("dosya sonunda fazladan veri var", "extra data after the end of the document"),
    "Unterminated string starting at": ("kapanmamış metin (tırnak eksik)", "unterminated string (missing quote)"),
    "Invalid control character at": ("metin içinde geçersiz karakter", "invalid control character inside a string"),
    "Invalid \\escape": (
        "geçersiz kaçış karakteri — Windows yollarında '\\' yerine '/' veya '\\\\' kullanın",
        "invalid escape — in Windows paths use '/' or '\\\\' instead of '\\'",
    ),
    "Invalid \\uXXXX escape": ("geçersiz \\u kaçış dizisi", "invalid \\u escape sequence"),
}


def _tr_json_error(exc: json.JSONDecodeError) -> str:
    msg = exc.msg
    for key, (tr, en) in _JSON_MSGS.items():
        if msg.startswith(key):
            msg = _(tr, en)
            break
    return _("satır {l}, sütun {c}: {m}", "line {l}, column {c}: {m}", l=exc.lineno, c=exc.colno, m=msg)


def slugify(text: str) -> str:
    """'Counter-Strike 2' → 'counter-strike-2' (kimlik üretimi için, Türkçe karakterler sadeleşir)."""
    text = text.replace("ı", "i").replace("İ", "i")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return text[:48].strip("-")


@dataclass
class LoadResult:
    items: list[AppItem] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    source: str = "primary"  # primary | backup | example | empty
    read_only: bool = False


def atomic_write_json(path: Path, data: Any) -> None:
    """JSON'u önce geçici dosyaya yazar, sonra atomik olarak yerine taşır."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class ConfigManager:
    def __init__(self, root: Path, example_path: Path | None = None):
        self.root = root
        self.config_dir = root / "config"
        self.apps_path = self.config_dir / "apps.json"
        self.backup_path = self.config_dir / "apps.json.bak"
        self.example_path = example_path or self.config_dir / "apps.example.json"
        self.settings_path = self.config_dir / "settings.json"
        self._raw_apps: dict[str, Any] | None = None
        self._read_only = False
        self._undo: list[tuple[str, bytes]] = []   # (açıklama, önceki apps.json içeriği)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ #
    # apps.json
    # ------------------------------------------------------------------ #
    def _read_json(self, path: Path) -> tuple[Any | None, str | None]:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            return None, _("{f} bulunamadı", "{f} not found", f=path.name)
        except OSError as exc:
            return None, _("{f} okunamadı: {e}", "{f} could not be read: {e}", f=path.name, e=exc.strerror or exc)
        if not text.strip():
            return None, _("{f} boş", "{f} is empty", f=path.name)
        try:
            return json.loads(text), None
        except json.JSONDecodeError as exc:
            return None, _("{f} geçerli JSON değil — {e}", "{f} is not valid JSON — {e}", f=path.name, e=_tr_json_error(exc))

    def _root_errors(self, data: Any, name: str) -> list[str]:
        return [f"{name}: {e}" for e in validate(data, APPS_ROOT_SCHEMA)]

    def load_apps(self) -> LoadResult:
        with self._lock:
            return self._load_apps_locked()

    def _load_apps_locked(self) -> LoadResult:
        result = LoadResult()

        if not self.apps_path.exists() and self.example_path.exists():
            shutil.copy2(self.example_path, self.apps_path)
            result.warnings.append(
                _("config/apps.json bulunamadı; örnek yapılandırmadan (apps.example.json) yeni bir dosya oluşturuldu.",
                  "config/apps.json not found; created a new one from the example configuration (apps.example.json).")
            )

        data, err = self._read_json(self.apps_path)
        if err is None:
            root_errs = self._root_errors(data, "apps.json")
            if root_errs:
                err = "; ".join(root_errs)

        if err is not None:
            result.errors.append(_("Yapılandırma hatası: {e}", "Configuration error: {e}", e=err))
            for source, path in (("backup", self.backup_path), ("example", self.example_path)):
                fb, fb_err = self._read_json(path)
                if fb_err is None and not self._root_errors(fb, path.name):
                    data = fb
                    result.source = source
                    break
            else:
                data = {"items": []}
                result.source = "empty"
            result.read_only = True
            label = {
                "backup": _("son sağlam yedek (apps.json.bak)", "the last good backup (apps.json.bak)"),
                "example": _("örnek yapılandırma (apps.example.json)", "the example configuration (apps.example.json)"),
                "empty": _("boş yapılandırma", "an empty configuration"),
            }[result.source]
            result.warnings.append(_(
                "Geçici olarak {l} kullanılıyor. apps.json düzeltilene kadar değişiklikler (favori vb.) kaydedilmeyecek.",
                "Temporarily using {l}. Changes (favorites etc.) will not be saved until apps.json is fixed.", l=label))

        items, item_errors = self._parse_items(data)
        result.items = items
        result.errors.extend(item_errors)
        groups, group_msgs = self._parse_groups(data, {i.id for i in items})
        result.groups = groups
        result.warnings.extend(group_msgs)

        self._raw_apps = data
        self._read_only = result.read_only

        # Hiç hata yoksa "son sağlam sürüm" yedeğini güncelle.
        if result.source == "primary" and not result.errors:
            self._update_backup()
        return result

    def _parse_items(self, data: dict[str, Any]) -> tuple[list[AppItem], list[str]]:
        items: list[AppItem] = []
        errors: list[str] = []
        seen: set[str] = set()
        for idx, raw in enumerate(data.get("items", [])):
            label = f"#{idx + 1}"
            if isinstance(raw, dict):
                label = f"#{idx + 1} '{raw.get('name') or raw.get('id') or '?'}'"
            errs = validate(raw, ITEM_SCHEMA, f"items[{idx}]")
            if errs:
                details = "\n    • ".join(str(e) for e in errs)
                errors.append(_("Öğe {l} atlandı:\n    • {d}", "Item {l} skipped:\n    • {d}", l=label, d=details))
                continue
            if raw["id"] in seen:
                errors.append(_("Öğe {l} atlandı: '{i}' kimliği birden fazla kez kullanılmış.",
                                "Item {l} skipped: id '{i}' is used more than once.", l=label, i=raw["id"]))
                continue
            seen.add(raw["id"])
            items.append(AppItem.from_dict(raw))
        return items, errors

    def _parse_groups(self, data: dict[str, Any], item_ids: set[str]) -> tuple[list[Group], list[str]]:
        groups: list[Group] = []
        msgs: list[str] = []
        for idx, raw in enumerate(data.get("groups") or []):
            errs = validate(raw, GROUP_SCHEMA, f"groups[{idx}]")
            if errs:
                msgs.append(_("Grup #{n} atlandı: {e}", "Group #{n} skipped: {e}", n=idx + 1, e="; ".join(map(str, errs))))
                continue
            group = Group.from_dict(raw)
            missing = [i for i in group.items if i not in item_ids]
            if missing:
                msgs.append(_("'{g}' grubunda bulunmayan öğeler yok sayıldı: {m}",
                              "Unknown items ignored in group '{g}': {m}", g=group.name, m=", ".join(missing)))
                group.items = [i for i in group.items if i in item_ids]
            group.stop = [i for i in group.stop if i in item_ids]
            groups.append(group)
        return groups, msgs

    # ------------------------------------------------------------------ #
    # Öğe ve grup düzenleme (arayüzdeki editör, tarayıcı, sürükle-bırak)
    # ------------------------------------------------------------------ #
    def _require_writable(self) -> dict[str, Any]:
        if self._read_only or self._raw_apps is None:
            raise ConfigError(
                _("Yapılandırma kaydedilemedi", "Configuration could not be saved"),
                _("apps.json şu anda hatalı; launcher yedekten çalışıyor.",
                  "apps.json currently has errors; the launcher is running from a backup."),
                _("Önce apps.json'daki hatayı düzeltin.", "Fix the error in apps.json first."),
                code="read_only",
            )
        return self._raw_apps

    def _write(self, label: str = "") -> None:
        try:
            if self.apps_path.exists():
                self._undo.append((label, self.apps_path.read_bytes()))
                del self._undo[:-20]  # son 20 değişiklik geri alınabilir
            atomic_write_json(self.apps_path, self._raw_apps)
        except OSError as exc:
            raise ConfigError(_("apps.json yazılamadı", "Could not write apps.json"), str(exc),
                              code="write_failed") from exc

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def undo(self) -> str | None:
        """Son değişikliği geri alır; geri alınan işlemin açıklamasını döndürür."""
        with self._lock:
            if not self._undo:
                return None
            label, content = self._undo.pop()
            data = json.loads(content.decode("utf-8-sig"))
            atomic_write_json(self.apps_path, data)
            self._raw_apps = data
            return label

    def bulk_update(self, ids: set[str], fn, label: str = "") -> int:
        """Seçili öğelerin ham sözlüklerine fn uygular; tek seferde yazar. Değişen sayısını döndürür."""
        with self._lock:
            data = self._require_writable()
            changed = 0
            for raw in data.get("items", []):
                if isinstance(raw, dict) and raw.get("id") in ids:
                    fn(raw)
                    self._check_raw(raw, ITEM_SCHEMA, raw["id"])
                    changed += 1
            if changed:
                self._write(label)
            return changed

    def delete_items(self, ids: set[str]) -> None:
        with self._lock:
            data = self._require_writable()
            data["items"] = [r for r in data.get("items", []) if not (isinstance(r, dict) and r.get("id") in ids)]
            for g in data.get("groups", []):
                g["items"] = [i for i in g.get("items", []) if i not in ids]
            self._write("delete")

    def raw_item(self, item_id: str) -> dict[str, Any] | None:
        """Editör için öğenin ham JSON kopyası (bilinmeyen/yorum alanları dahil)."""
        with self._lock:
            for raw in (self._raw_apps or {}).get("items", []):
                if isinstance(raw, dict) and raw.get("id") == item_id:
                    return copy.deepcopy(raw)
        return None

    def raw_group(self, group_id: str) -> dict[str, Any] | None:
        with self._lock:
            for raw in (self._raw_apps or {}).get("groups", []):
                if isinstance(raw, dict) and raw.get("id") == group_id:
                    return copy.deepcopy(raw)
        return None

    def existing_ids(self, key: str = "items") -> set[str]:
        return {r.get("id") for r in (self._raw_apps or {}).get(key, []) if isinstance(r, dict)}

    def unique_id(self, base: str, key: str = "items") -> str:
        base = slugify(base) or "oge"
        taken = self.existing_ids(key)
        if base not in taken:
            return base
        n = 2
        while f"{base}-{n}" in taken:
            n += 1
        return f"{base}-{n}"

    def _check_raw(self, raw: dict[str, Any], schema: dict[str, Any], label: str) -> None:
        errs = validate(raw, schema, label)
        if errs:
            raise ConfigError(_("Geçersiz değerler", "Invalid values"), "\n".join(f"• {e}" for e in errs), code="invalid")

    def raw_apps(self) -> dict[str, Any] | None:
        """apps.json'un ham hâli (eşitleme için kopya)."""
        with self._lock:
            return copy.deepcopy(self._raw_apps) if self._raw_apps is not None else None

    def replace_apps(self, data: dict[str, Any], label: str = "sync") -> None:
        """apps.json'u bütünüyle değiştirir (☁ eşitleme). Önceki hâl geri alınabilir."""
        from .schema import APPS_ROOT_SCHEMA

        errs = validate(data, APPS_ROOT_SCHEMA)
        if errs:
            raise ConfigError(_("Eşitlenen apps.json geçersiz", "The synced apps.json is invalid"),
                              "\n".join(map(str, errs[:5])), code="invalid")
        with self._lock:
            self._require_writable()
            self._raw_apps = copy.deepcopy(data)
            self._write(label)

    def add_group_bundle(self, group: dict[str, Any], items: list[dict[str, Any]]) -> str:
        """Paylaşılan grubu kartlarıyla ekler; kart kimlikleri çakışırsa grup yeni kimlikleri kullanır."""
        with self._lock:
            data = self._require_writable()
            mapping: dict[str, str] = {}
            for raw in items:
                raw = copy.deepcopy(raw)
                old = raw.get("id") or raw.get("name", "")
                raw["id"] = self.unique_id(old)
                self._check_raw(raw, ITEM_SCHEMA, raw["id"])
                data.setdefault("items", []).append(raw)
                mapping[old] = raw["id"]
            g = copy.deepcopy(group)
            g["id"] = self.unique_id(g.get("id") or g.get("name", "grup"), "groups")
            g["items"] = [mapping.get(i, i) for i in g.get("items", []) if i in mapping]
            g["stop"] = [mapping[i] for i in g.get("stop", []) if i in mapping]
            if not g["stop"]:
                g.pop("stop")
            self._check_raw(g, GROUP_SCHEMA, g["id"])
            data.setdefault("groups", []).append(g)
            self._write("add")
            return g["id"]

    def add_items(self, raws: list[dict[str, Any]]) -> list[str]:
        """Yeni öğeler ekler (kimlik çakışırsa -2, -3… eklenir); eklenen kimlikleri döndürür."""
        with self._lock:
            data = self._require_writable()
            added: list[str] = []
            for raw in raws:
                raw = copy.deepcopy(raw)
                raw["id"] = self.unique_id(raw.get("id") or raw.get("name", ""))
                self._check_raw(raw, ITEM_SCHEMA, raw["id"])
                data.setdefault("items", []).append(raw)
                added.append(raw["id"])
            self._write("add")
            return added

    def update_item(self, item_id: str, raw: dict[str, Any]) -> None:
        with self._lock:
            data = self._require_writable()
            self._check_raw(raw, ITEM_SCHEMA, raw.get("id", item_id))
            items = data.setdefault("items", [])
            if raw["id"] != item_id and raw["id"] in self.existing_ids():
                raise ConfigError(_("Bu kimlik zaten kullanılıyor", "This id is already in use"), raw["id"], code="dup")
            for idx, cur in enumerate(items):
                if isinstance(cur, dict) and cur.get("id") == item_id:
                    items[idx] = raw
                    break
            else:
                raise ConfigError(_("Öğe bulunamadı", "Item not found"), item_id)
            if raw["id"] != item_id:  # gruplardaki referansları da güncelle
                for g in data.get("groups", []):
                    g["items"] = [raw["id"] if i == item_id else i for i in g.get("items", [])]
            self._write("edit")

    def delete_item(self, item_id: str) -> None:
        with self._lock:
            data = self._require_writable()
            data["items"] = [r for r in data.get("items", []) if not (isinstance(r, dict) and r.get("id") == item_id)]
            for g in data.get("groups", []):
                g["items"] = [i for i in g.get("items", []) if i != item_id]
            self._write("delete")

    def move_item(self, item_id: str, before_id: str | None) -> None:
        """Öğeyi before_id'nin önüne (None ise sona) taşır — elle sıralama için."""
        with self._lock:
            data = self._require_writable()
            items = data.get("items", [])
            moving = next((r for r in items if isinstance(r, dict) and r.get("id") == item_id), None)
            if moving is None or item_id == before_id:
                return
            items.remove(moving)
            idx = next((n for n, r in enumerate(items) if isinstance(r, dict) and r.get("id") == before_id), len(items))
            items.insert(idx, moving)
            self._write("move")

    def save_group(self, raw: dict[str, Any], old_id: str | None = None) -> str:
        with self._lock:
            data = self._require_writable()
            if not raw.get("id"):
                raw["id"] = self.unique_id(raw.get("name", "grup"), "groups")
            self._check_raw(raw, GROUP_SCHEMA, raw["id"])
            groups = data.setdefault("groups", [])
            for idx, cur in enumerate(groups):
                if cur.get("id") == (old_id or raw["id"]):
                    groups[idx] = raw
                    break
            else:
                groups.append(raw)
            self._write("group")
            return raw["id"]

    def delete_group(self, group_id: str) -> None:
        with self._lock:
            data = self._require_writable()
            data["groups"] = [g for g in data.get("groups", []) if g.get("id") != group_id]
            self._write("group")

    def _update_backup(self) -> None:
        try:
            cur = self.apps_path.read_bytes()
            if self.backup_path.exists() and hashlib.sha256(
                self.backup_path.read_bytes()
            ).digest() == hashlib.sha256(cur).digest():
                return
            self.backup_path.write_bytes(cur)
        except OSError:
            pass  # yedek alınamaması uygulamayı durdurmamalı

    @property
    def read_only(self) -> bool:
        return self._read_only

    def set_favorite(self, item_id: str, value: bool) -> None:
        """Favori durumunu apps.json'a yazar (diğer alanlar/yorumlar korunur)."""
        with self._lock:
            self._require_writable()
            for raw in self._raw_apps.get("items", []):
                if isinstance(raw, dict) and raw.get("id") == item_id:
                    raw["favorite"] = value
                    break
            else:
                raise ConfigError(_("Öğe bulunamadı", "Item not found"),
                                  _("'{i}' apps.json içinde yok.", "'{i}' is not in apps.json.", i=item_id))
            self._write("favorite")

    def find_item_line(self, item_id: str) -> int:
        """Öğenin apps.json'daki satır numarası (düzenleyicide doğrudan açmak için)."""
        try:
            for no, line in enumerate(self.apps_path.read_text(encoding="utf-8").splitlines(), 1):
                if f'"{item_id}"' in line and '"id"' in line:
                    return no
        except OSError:
            pass
        return 1

    # ------------------------------------------------------------------ #
    # settings.json
    # ------------------------------------------------------------------ #
    def load_settings(self) -> tuple[Settings, list[str]]:
        errors: list[str] = []
        if not self.settings_path.exists():
            try:
                atomic_write_json(self.settings_path, DEFAULT_SETTINGS)
            except OSError:
                pass
            return Settings.from_dict(DEFAULT_SETTINGS), []
        data, err = self._read_json(self.settings_path)
        if err is not None:
            return Settings.from_dict(DEFAULT_SETTINGS), [
                _("Ayar hatası: {e}. Varsayılan ayarlar kullanılıyor.", "Settings error: {e}. Using default settings.", e=err)
            ]
        schema_errs = validate(data, SETTINGS_SCHEMA)
        if schema_errs:
            errors.extend(f"settings.json: {e}" for e in schema_errs)
            data = self._drop_bad_settings(data, schema_errs)
            errors.append(_("Hatalı ayarlar yok sayıldı; yerlerine varsayılan değerler kullanılıyor.",
                            "Invalid settings were ignored; default values are used instead."))
        merged = {**DEFAULT_SETTINGS, **data}
        return Settings.from_dict(merged), errors

    def raw_settings(self) -> dict[str, Any]:
        """settings.json'un ham hâli (yorumlar ve bilinmeyen alanlar dahil), varsayılanlarla tamamlanmış."""
        data, _err = self._read_json(self.settings_path)
        merged = dict(DEFAULT_SETTINGS)
        if isinstance(data, dict):
            merged.update(data)
        return copy.deepcopy(merged)

    def write_settings(self, data: dict[str, Any]) -> None:
        errs = validate(data, SETTINGS_SCHEMA)
        if errs:
            raise ConfigError(_("Geçersiz ayarlar", "Invalid settings"), "\n".join(f"• {e}" for e in errs), code="invalid")
        _old, read_err = self._read_json(self.settings_path)
        if read_err is not None and self.settings_path.exists():
            # Okunamayan (bozuk) dosya kaybolmasın: elle düzeltilebilsin diye kenara al
            try:
                shutil.copy2(self.settings_path, self.settings_path.with_name(f"settings.json.bozuk-{int(time.time())}"))
            except OSError:
                pass
        try:
            atomic_write_json(self.settings_path, data)
        except OSError as exc:
            raise ConfigError(_("settings.json yazılamadı", "Could not write settings.json"), str(exc)) from exc

    def set_setting(self, key: str, value: Any) -> None:
        """Tek bir ayarı settings.json'a yazar; diğer anahtarlar ve yorumlar korunur."""
        data, err = self._read_json(self.settings_path)
        if err is not None and self.settings_path.exists():
            raise ConfigError(_("settings.json güncellenemedi", "Could not update settings.json"), err,
                              _("Önce settings.json'daki hatayı düzeltin.", "Fix the error in settings.json first."))
        if not isinstance(data, dict):
            data = dict(DEFAULT_SETTINGS)
        data[key] = value
        try:
            atomic_write_json(self.settings_path, data)
        except OSError as exc:
            raise ConfigError(_("settings.json yazılamadı", "Could not write settings.json"), str(exc)) from exc

    @staticmethod
    def _drop_bad_settings(data: Any, schema_errs: list) -> dict[str, Any]:
        """Yalnızca hatalı ayarları (veya hatalı tek bir sürücüyü) atar, gerisini korur."""
        if not isinstance(data, dict):
            return {}
        allowed = SETTINGS_SCHEMA["properties"]
        bad_keys: set[str] = set()
        bad_drives: set[str] = set()
        for e in schema_errs:
            parts = e.path.split(".") if e.path else []
            if not parts:
                continue
            if parts[0] == "drives" and len(parts) >= 2:
                bad_drives.add(parts[1])
            else:
                bad_keys.add(parts[0])
        clean = {
            k: v for k, v in data.items()
            if (k in allowed or k.startswith("_")) and k not in bad_keys
        }
        if isinstance(clean.get("drives"), dict):
            clean["drives"] = {
                k: v for k, v in clean["drives"].items()
                if k not in bad_drives and (k.startswith("_") or isinstance(v, dict))
            }
        elif "drives" in clean:
            clean.pop("drives")
        return clean
