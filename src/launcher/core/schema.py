"""apps.json / settings.json şemaları ve bağımlılıksız mini doğrulayıcı.

jsonschema paketine bağımlı olmamak ve hata mesajlarını tamamen Türkçe
üretebilmek için JSON Schema'nın burada kullanılan alt kümesini kendimiz
uyguluyoruz: type, enum, required, properties, patternProperties,
additionalProperties, items, minLength, pattern, minProperties,
minimum, exclusiveMinimum.

'_' ile başlayan anahtarlar her nesnede serbesttir (yorum/not için).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from ..i18n import _
from .models import ALL_CATEGORY_NAMES, OS_OVERRIDES, PROFILE_TYPES

_COMMENT = {"^_": {}}  # "_not": "..." gibi yorum alanlarına izin ver

_STR_LIST = {"type": "array", "items": {"type": "string", "minLength": 1}}
_OPT_STR = {"type": ["string", "null"]}

PROFILE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["type", "target"],
    "additionalProperties": False,
    "patternProperties": _COMMENT,
    "properties": {
        "type": {"enum": list(PROFILE_TYPES)},
        "target": {"type": "string", "minLength": 1},
        "args": {"type": "array", "items": {"type": "string"}},
        "working_dir": _OPT_STR,
        "env": {"type": "object", "additionalProperties": {"type": "string"}},
        "pre_commands": _STR_LIST,
        "post_commands": _STR_LIST,
        "require_mount": _OPT_STR,
        "check_path": _OPT_STR,
        "interpreter": _OPT_STR,
        "timeout": {"type": ["number", "null"], "exclusiveMinimum": 0},
        "restart_on_crash": {"type": "boolean"},
        "runner": {"enum": ["wine", "proton", "umu", None]},
        "android_via": {"enum": ["auto", "waydroid", "adb", None]},
        "adb_device": _OPT_STR,
        "mirror": {"type": "boolean"},
        "broadcast": _OPT_STR,
        "wine_prefix": _OPT_STR,
        "proton_path": _OPT_STR,
        "wrappers": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "env_file": _OPT_STR,
        "gpu": {"enum": ["discrete", "integrated", None]},
        "priority": {"enum": ["low", "below", "above", "high", None]},
        "run_as_admin": {"type": "boolean"},
        "interactive": {"type": "boolean"},
        "stop_command": _OPT_STR,
        "terminal": {"type": "boolean"},
        "scope": {"enum": ["user", "system"]},
        "health": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "patternProperties": _COMMENT,
            "properties": {
                "url": {"type": "string", "minLength": 1},
                "host": {"type": "string", "minLength": 1},
                "port": {"type": "integer", "minimum": 1},
                "interval": {"type": "number", "exclusiveMinimum": 0},
                "grace": {"type": "number", "minimum": 0},
                "restart": {"type": "boolean"},
                "max_restarts": {"type": "integer", "minimum": 0},
            },
        },
    },
}

ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "name", "category", "profiles"],
    "additionalProperties": False,
    "patternProperties": _COMMENT,
    "properties": {
        "id": {"type": "string", "pattern": r"^[a-z0-9][a-z0-9_-]*$"},
        "name": {"type": "string", "minLength": 1},
        "description": {"type": "string"},
        "category": {"enum": list(ALL_CATEGORY_NAMES)},
        "tags": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "favorite": {"type": "boolean"},
        "os_override": {"enum": list(OS_OVERRIDES)},
        "icon": _OPT_STR,
        "autostart": {"type": "boolean"},
        "vr": {"type": "boolean"},
        "schedule": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["time", "action"],
                "additionalProperties": False,
                "patternProperties": _COMMENT,
                "properties": {
                    "time": {"type": "string", "pattern": r"^([01]\d|2[0-3]):[0-5]\d$"},
                    "days": {"type": "array", "items": {"type": "integer", "minimum": 0}},
                    "action": {"enum": ["start", "stop"]},
                },
            },
        },
        "saves": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "backup_saves_on_exit": {"type": "boolean"},
        "requires": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "close_before": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "requires_network": {"type": "boolean"},
        "daily_limit_minutes": {"type": "integer", "minimum": 0},
        "controller_profile": {"type": "string"},
        "profiles": {
            "type": "object",
            "minProperties": 1,
            "additionalProperties": False,
            "patternProperties": _COMMENT,
            "properties": {"linux": PROFILE_SCHEMA, "windows": PROFILE_SCHEMA, "macos": PROFILE_SCHEMA},
        },
    },
}

APPS_ROOT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["items"],
    "additionalProperties": False,
    "patternProperties": _COMMENT,
    "properties": {
        "version": {"type": "integer", "minimum": 1},
        "items": {"type": "array"},  # öğeler tek tek ITEM_SCHEMA ile doğrulanır
        "groups": {"type": "array"},  # gruplar tek tek GROUP_SCHEMA ile doğrulanır
    },
}

GROUP_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["id", "name", "items"],
    "additionalProperties": False,
    "patternProperties": _COMMENT,
    "properties": {
        "id": {"type": "string", "pattern": r"^[a-z0-9][a-z0-9_-]*$"},
        "name": {"type": "string", "minLength": 1},
        "icon": _OPT_STR,
        "items": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "delay": {"type": "number", "minimum": 0},
        "stop": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "game_mode": {"type": "boolean"},
    },
}

DRIVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "patternProperties": _COMMENT,
    "properties": {
        "label": {"type": "string"},
        "linux": _OPT_STR,
        "windows": _OPT_STR,
        "macos": _OPT_STR,
        "device": _OPT_STR,
        "uuid": _OPT_STR,
    },
}

SETTINGS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "patternProperties": _COMMENT,
    "properties": {
        "drives": {
            "type": "object",
            "patternProperties": {"^_": {}, r"^[A-Za-z][A-Za-z0-9_]*$": DRIVE_SCHEMA},
            "additionalProperties": False,
        },
        "command_timeout": {"type": "number", "exclusiveMinimum": 0},
        "stop_grace_seconds": {"type": "number", "minimum": 0},
        "confirm_dangerous": {"type": "boolean"},
        "dry_run": {"type": "boolean"},
        "recent_limit": {"type": "integer", "minimum": 0},
        "editor": {"type": "string"},
        "log_max_lines": {"type": "integer", "minimum": 100},
        "status_refresh_seconds": {"type": "number", "minimum": 1},
        "shell_linux": {"type": "string", "minLength": 1},
        "hide_unsupported": {"type": "boolean"},
        "language": {"enum": ["auto", "tr", "en"]},
        "check_updates": {"type": "boolean"},
        "auto_update": {"type": "boolean"},
        "theme": {"enum": ["dark", "light", "auto"]},
        "view": {"enum": ["grid", "compact", "list"]},
        "sort": {"enum": ["favorites", "name", "usage", "playtime", "recent", "forgotten", "manual"]},
        "minimize_to_tray": {"type": "boolean"},
        "dual_boot": {"enum": ["auto", "on", "off"]},
        "remote_enabled": {"type": "boolean"},
        "remote_port": {"type": "integer", "minimum": 1024, "maximum": 65535},
        "vr_runtime": {"enum": ["auto", "steamvr", "monado", "wivrn", "alvr", "oculus", "virtualdesktop", "none"]},
        "vr_headset_warning": {"type": "boolean"},
        "reboot_target": {"type": "string"},
        "animations": {"type": "boolean"},
        "gamepad": {"type": "boolean"},
        "discord_presence": {"type": "boolean"},
        "discord_client_id": {"type": "string", "pattern": "^[0-9]*$"},
        "plugins_enabled": {"type": "boolean"},
        "notifications": {"type": "boolean"},
        "steamgriddb_api_key": {"type": "string"},
        "setup_done": {"type": "boolean"},
        "disk_warn_percent": {"type": "integer", "minimum": 0},
        "card_scale": {"type": "number", "minimum": 0.5},
        "font_scale": {"type": "number", "minimum": 0.5},
        "accent": {"enum": ["purple", "blue", "green", "orange", "pink", "red", "teal"]},
        "saved_filters": {"type": "array", "items": {"type": "object"}},
        "detect_external": {"type": "boolean"},
        "protondb": {"type": "boolean"},
        "game_mode": {"type": "boolean"},
        "game_mode_close": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "game_mode_power": {"type": "boolean"},
        "mangohud": {"type": "boolean"},
        "perf_stats": {"type": "boolean"},
        "save_mirror": {"type": "string"},
        "background": {"enum": ["none", "cover"]},
        "remote_pc": {"type": "boolean"},
        "remote_screen": {"type": "boolean"},
        "remote_notify": {"type": "boolean"},
        "quick_hotkey": {"type": "string", "pattern": r"^((ctrl|alt|shift|win)\+)*[a-z0-9]+$|^$"},
        "overlay_hotkey": {"type": "string", "pattern": r"^((ctrl|alt|shift|win)\+)*[a-z0-9]+$|^$"},
        "clip_hotkey": {"type": "string", "pattern": r"^((ctrl|alt|shift|win)\+)*[a-z0-9]+$|^$"},
        "clips": {"type": "boolean"},
        "hltb": {"type": "boolean"},
        "steam_api_key": {"type": "string", "pattern": r"^[A-Fa-f0-9]*$"},
        "steam_id": {"type": "string", "pattern": r"^(\d{17})?$"},
        "sync_dir": {"type": "string"},
        "home_dashboard": {"type": "boolean"},
        "collections": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "rule"],
                "additionalProperties": False,
                "patternProperties": _COMMENT,
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string", "minLength": 1},
                    "icon": {"type": "string"},
                    "rule": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "category": {"type": "string"},
                            "tags_all": {"type": "array", "items": {"type": "string"}},
                            "tags_any": {"type": "array", "items": {"type": "string"}},
                            "favorite": {"type": "boolean"},
                            "vr": {"type": "boolean"},
                            "never_played": {"type": "boolean"},
                            "played_within": {"type": "number", "minimum": 0},
                            "not_played_for": {"type": "number", "minimum": 0},
                            "min_hours": {"type": "number", "minimum": 0},
                            "top": {"type": "integer", "minimum": 1},
                        },
                    },
                },
            },
        },
        "schedules": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["time", "action"],
                "additionalProperties": False,
                "patternProperties": _COMMENT,
                "properties": {
                    "time": {"type": "string", "pattern": r"^([01]\d|2[0-3]):[0-5]\d$"},
                    "days": {"type": "array", "items": {"type": "integer", "minimum": 0}},
                    "action": {"enum": ["start", "stop", "start_group", "stop_group", "sleep", "shutdown"]},
                    "target": {"type": "string"},
                    "enabled": {"type": "boolean"},
                },
            },
        },
    },
}


@dataclass
class SchemaError:
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.path or _('(kök)', '(root)')}: {self.message}"


_TYPE_NAMES = {
    "object": ("nesne ({…})", "object ({…})"),
    "array": ("liste ([…])", "list ([…])"),
    "string": ("metin", "string"),
    "boolean": ("true/false", "true/false"),
    "integer": ("tam sayı", "integer"),
    "number": ("sayı", "number"),
    "null": ("null", "null"),
}


def _type_name(t: str) -> str:
    tr, en = _TYPE_NAMES[t]
    return _(tr, en)


def _type_ok(value: Any, t: str) -> bool:
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "boolean":
        return isinstance(value, bool)
    return isinstance(
        value, {"object": dict, "array": list, "string": str, "null": type(None)}[t]
    )


def _type_of(value: Any) -> str:
    for t in ("boolean", "integer", "number", "string", "array", "object", "null"):
        if _type_ok(value, t):
            return _type_name(t)
    return type(value).__name__


def _join(path: str, key: str | int) -> str:
    if isinstance(key, int):
        return f"{path}[{key}]"
    return f"{path}.{key}" if path else key


def validate(value: Any, schema: dict[str, Any], path: str = "") -> list[SchemaError]:
    """Değeri şemaya göre doğrular, Türkçe hata listesi döndürür."""
    errors: list[SchemaError] = []

    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(value, t) for t in types):
            expected = _(" veya ", " or ").join(_type_name(t) for t in types)
            return [SchemaError(path, _("tür hatalı: {e} bekleniyordu, {f} bulundu",
                                        "wrong type: expected {e}, got {f}", e=expected, f=_type_of(value)))]

    if "enum" in schema and value not in schema["enum"]:
        allowed = ", ".join(repr(v) for v in schema["enum"])
        errors.append(SchemaError(path, _("geçersiz değer {v!r}; izin verilenler: {a}",
                                          "invalid value {v!r}; allowed: {a}", v=value, a=allowed)))

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(SchemaError(path, _("boş bırakılamaz", "must not be empty")))
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(
                SchemaError(
                    path,
                    _("biçim hatalı: {v!r} (yalnızca küçük harf, rakam, '-' ve '_' kullanılabilir)",
                      "invalid format: {v!r} (only lowercase letters, digits, '-' and '_' are allowed)", v=value),
                )
            )

    if _type_ok(value, "number"):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(SchemaError(path, _("en az {m} olmalı", "must be at least {m}", m=schema["minimum"])))
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(SchemaError(path, _("{m} değerinden büyük olmalı", "must be greater than {m}",
                                              m=schema["exclusiveMinimum"])))

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(SchemaError(path, _("'{k}' alanı zorunlu ama eksik", "required field '{k}' is missing", k=key)))
        props = schema.get("properties", {})
        patterns = schema.get("patternProperties", {})
        additional = schema.get("additionalProperties", True)
        unknown: list[str] = []
        for key, sub in value.items():
            sub_path = _join(path, key)
            if key in props:
                errors.extend(validate(sub, props[key], sub_path))
                continue
            matched = [s for pat, s in patterns.items() if re.search(pat, key)]
            if matched:
                for s in matched:
                    errors.extend(validate(sub, s, sub_path))
            elif additional is False:
                unknown.append(key)
            elif isinstance(additional, dict):
                errors.extend(validate(sub, additional, sub_path))
        if unknown:
            known = ", ".join(props) if props else "-"
            errors.append(
                SchemaError(
                    path,
                    _("bilinmeyen alan(lar): {u} (yazım hatası olabilir; geçerli alanlar: {k})",
                      "unknown field(s): {u} (possibly a typo; valid fields: {k})", u=", ".join(unknown), k=known),
                )
            )
        if len([k for k in value if not k.startswith("_")]) < schema.get("minProperties", 0):
            errors.append(SchemaError(path, _("en az bir profil (linux veya windows) tanımlanmalı",
                                              "at least one profile (linux or windows) is required")))

    if isinstance(value, list) and "items" in schema:
        for i, sub in enumerate(value):
            errors.extend(validate(sub, schema["items"], _join(path, i)))

    return errors
