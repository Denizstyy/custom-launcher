"""🔗 Kart paylaşımı: bir kartı bağlantı / QR koda çevirir, bağlantıdan kart ekler.

Bağlantı: https://custom-launcher.vercel.app/add#c=<base64url(zlib(JSON))>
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
    data = json.dumps({"v": 1, "item": _clean(raw)}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    token = base64.urlsafe_b64encode(zlib.compress(data, 9)).decode("ascii").rstrip("=")
    url = f"{SITE}#c={token}"
    if len(url) > MAX_LEN:
        raise LauncherError(_("Kart paylaşmak için çok büyük", "The card is too big to share"),
                            _("Uzun komutları / betikleri kısaltın.", "Shorten long commands / scripts."), code="share_too_big")
    return url


def decode(text: str) -> dict[str, Any]:
    """Bağlantıdan (ya da yalnızca koddan) kartın ham verisini çıkarır ve doğrular."""
    from .schema import ITEM_SCHEMA, validate

    text = (text or "").strip()
    m = _LINK.search(text)
    token = m.group(1) if m else text
    bad = LauncherError(_("Geçersiz paylaşım bağlantısı", "Invalid share link"),
                        _("Bağlantıyı eksiksiz kopyaladığınızdan emin olun.", "Make sure you copied the whole link."),
                        code="share_invalid")
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,8000}", token):
        raise bad
    try:
        raw = zlib.decompressobj().decompress(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)), 200_000)
        data = json.loads(raw.decode("utf-8"))
        item = data["item"]
    except (ValueError, KeyError, TypeError, zlib.error):
        raise bad from None
    if not isinstance(item, dict):
        raise bad
    item = _clean(item)
    errs = validate(item, ITEM_SCHEMA)
    if errs:
        raise LauncherError(_("Paylaşılan kart bu sürümde geçersiz", "The shared card is not valid in this version"),
                            "\n".join(str(e) for e in errs[:5]), code="share_invalid")
    return item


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
