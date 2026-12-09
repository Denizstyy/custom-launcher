"""🔗 Kart paylaşımı: bir kartı bağlantı / QR koda çevirir, bağlantıdan kart ekler.

Bağlantı: https://custom-launcher.vercel.app/add#c=<base64url(zlib(JSON))>
JSON: {"v": 1, "item": {...}} (tek kart) ya da {"v": 1, "group": {...}, "items": [...]} (grup / profil).
Kartın verisi adresin # kısmındadır, yani hiçbir sunucuya gönderilmez. Site yalnızca kartı gösterir.

Güvenlik: içe aktarılan kart her zaman kullanıcıya gösterilir ve onay ister. Kendiliğinden çalışmasın
diye otomatik başlatma, zamanlama, bağımlılıklar ve favori bilgisi atılır; kimlik yeniden üretilir.
"""

from __future__ import annotations

import base64
import copy
import json
import re
import zlib
from typing import Any

from .errors import LauncherError
from ..i18n import _

SITE = "https://custom-launcher.vercel.app/add"
MAX_LEN = 6000                 # QR koda sığsın
DROP_KEYS = ("favorite", "autostart", "schedule", "requires", "close_before", "daily_limit_minutes",
             "backup_saves_on_exit")
_LINK = re.compile(r"[#&?]c=([A-Za-z0-9_-]+)")


def _clean(raw: dict[str, Any]) -> dict[str, Any]:
    item = copy.deepcopy(raw)
    for k in DROP_KEYS:
        item.pop(k, None)
    for k in [k for k in item if k.startswith("_")]:
        item.pop(k)
    return item


def encode(raw: dict[str, Any]) -> str:
    return _token({"v": 1, "item": _clean(raw)})


def _token(payload: dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    url = f"{SITE}#c=" + base64.urlsafe_b64encode(zlib.compress(data, 9)).decode("ascii").rstrip("=")
    if len(url) > MAX_LEN:
        raise LauncherError(_("Paylaşmak için çok büyük", "Too big to share"),
                            _("Uzun komutları / betikleri kısaltın ya da daha az kart seçin.",
                              "Shorten long commands / scripts or pick fewer cards."), code="share_too_big")
    return url


def encode_group(group: dict[str, Any], items: list[dict[str, Any]]) -> str:
    """Grubu (profil) içindeki kartlarla birlikte tek bağlantıya çevirir."""
    g = {k: v for k, v in group.items() if not k.startswith("_")}
    return _token({"v": 1, "group": g, "items": [_clean(i) for i in items]})


def _bad() -> LauncherError:
    return LauncherError(_("Geçersiz paylaşım bağlantısı", "Invalid share link"),
                         _("Bağlantıyı eksiksiz kopyaladığınızdan emin olun.", "Make sure you copied the whole link."),
                         code="share_invalid")


def _payload(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    m = _LINK.search(text)
    token = m.group(1) if m else text
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,8000}", token):
        raise _bad()
    try:
        raw = zlib.decompressobj().decompress(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)), 400_000)
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, TypeError, zlib.error):
        raise _bad() from None
    if not isinstance(data, dict):
        raise _bad()
    return data


def _valid_item(item: Any) -> dict[str, Any]:
    from .schema import ITEM_SCHEMA, validate

    if not isinstance(item, dict):
        raise _bad()
    item = _clean(item)
    errs = validate(item, ITEM_SCHEMA)
    if errs:
        raise LauncherError(_("Paylaşılan kart bu sürümde geçersiz", "The shared card is not valid in this version"),
                            "\n".join(str(e) for e in errs[:5]), code="share_invalid")
    return item


def decode(text: str) -> dict[str, Any]:
    """Bağlantıdan (ya da yalnızca koddan) tek kartın ham verisini çıkarır ve doğrular."""
    data = _payload(text)
    if "item" not in data:
        raise _bad()
    return _valid_item(data["item"])


def decode_any(text: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """(grup ya da None, kartlar). Tek kart bağlantısında grup None'dır."""
    from .schema import GROUP_SCHEMA, validate

    data = _payload(text)
    if "item" in data:
        return None, [_valid_item(data["item"])]
    group, items = data.get("group"), data.get("items")
    if not isinstance(group, dict) or not isinstance(items, list) or not items or len(items) > 40:
        raise _bad()
    items = [_valid_item(i) for i in items]
    group = {k: v for k, v in group.items() if not k.startswith("_")}
    if validate(group, GROUP_SCHEMA):
        raise _bad()
    return group, items


def describe(item: dict[str, Any]) -> list[tuple[str, str]]:
    """Onay penceresi için (işletim sistemi, 'tür: hedef / komut') satırları."""
    out = []
    for os_name, prof in (item.get("profiles") or {}).items():
        if os_name.startswith("_") or not isinstance(prof, dict):
            continue
        parts = [f"{prof.get('type', '?')}: {prof.get('target', '')}"]
        if prof.get("args"):
            parts.append(" ".join(map(str, prof["args"])))
        for key, label in (("pre_commands", "pre"), ("post_commands", "post"), ("wrappers", "wrap")):
            for cmd in prof.get(key) or []:
                parts.append(f"[{label}] {cmd}")
        for key in ("stop_command", "interpreter", "env_file"):
            if prof.get(key):
                parts.append(f"[{key}] {prof[key]}")
        if prof.get("env"):
            parts.append("[env] " + ", ".join(f"{k}={v}" for k, v in prof["env"].items()))
        if prof.get("run_as_admin"):
            parts.append("[admin]")
        out.append((os_name, " · ".join(parts)))
    return out
