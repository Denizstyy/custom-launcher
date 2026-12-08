"""Duyurular: depodaki website/announcement.json dosyasından kısa bir mesaj alıp bir kez gösterir.

Güncelleme mekanizmasından bağımsızdır: yeni bir sürüm çıkmadan da (ör. "eski sürümdeyseniz şu komutu
çalıştırın") herkese ulaşmak için kullanılır. Güvenlik için yalnızca METİN ve bir bağlantı gösterilir;
hiçbir şey indirilmez ya da çalıştırılmaz. Bağlantı yalnızca izin verilen adreslere gidebilir.

announcement.json biçimi (alanların hepsi isteğe bağlı, yalnızca id ve message zorunlu):

    {
      "id": "2026-12-v1.14",                 // her yeni duyuruda değiştirin; aynı id bir kez gösterilir
      "title":   {"tr": "...", "en": "..."},
      "message": {"tr": "...", "en": "..."},
      "url": "https://github.com/Denizstyy/custom-launcher/releases/latest",
      "min_version": "1.0.0",                // bu sürümden eskilere gösterme
      "max_version": "1.13.99",              // bu sürümden yenilere gösterme
      "until": "2027-03-01"                  // bu tarihten sonra gösterme
    }

Boş nesne ({}) ya da "id" olmaması "duyuru yok" demektir.
"""

from __future__ import annotations

import datetime as _dt
import json
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from .. import __version__
from .updater import REPO, USER_AGENT, parse_version

ANNOUNCE_URL = f"https://raw.githubusercontent.com/{REPO}/main/website/announcement.json"
SEEN_FILE = "announcements_seen.json"
MAX_BYTES = 16 * 1024
MAX_TEXT = 1200
ALLOWED_LINKS = (
    ("github.com", f"/{REPO}"),
    ("custom-launcher.vercel.app", "/"),
)


@dataclass(frozen=True)
class Announcement:
    id: str
    title: str
    message: str
    url: str | None = None


def _pick(value, lang: str) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        text = value.get(lang) or value.get("en") or value.get("tr") or ""
        return text if isinstance(text, str) else ""
    return ""


def safe_url(url) -> str | None:
    """Yalnızca https ve izin verilen site/yollar; diğer her şey yok sayılır."""
    if not isinstance(url, str) or len(url) > 300:
        return None
    try:
        p = urlparse(url)
    except ValueError:
        return None
    if p.scheme != "https" or p.username or p.password or p.port:
        return None
    for host, prefix in ALLOWED_LINKS:
        if p.hostname == host and (p.path == prefix or p.path.startswith(prefix.rstrip("/") + "/")):
            return url
    return None


def parse(data, lang: str, version: str = __version__, today: _dt.date | None = None) -> Announcement | None:
    """JSON verisini doğrular; bu sürüme ve tarihe uygun bir duyuru varsa döndürür."""
    if not isinstance(data, dict):
        return None
    ann_id = data.get("id")
    if not isinstance(ann_id, str) or not ann_id.strip() or len(ann_id) > 100:
        return None
    message = _pick(data.get("message"), lang).strip()[:MAX_TEXT]
    if not message:
        return None
    cur = parse_version(version)
    lo, hi = data.get("min_version"), data.get("max_version")
    if isinstance(lo, str) and cur < parse_version(lo):
        return None
    if isinstance(hi, str) and cur > parse_version(hi):
        return None
    until = data.get("until")
    if isinstance(until, str):
        try:
            if (today or _dt.date.today()) > _dt.date.fromisoformat(until):
                return None
        except ValueError:
            pass
    title = _pick(data.get("title"), lang).strip()[:120]
    return Announcement(ann_id.strip(), title, message, safe_url(data.get("url")))


def fetch(timeout: float = 8) -> dict:
    req = urllib.request.Request(ANNOUNCE_URL, headers={"User-Agent": USER_AGENT, "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — sabit https adresi
        raw = resp.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return {}
    return json.loads(raw.decode("utf-8"))


def _seen_path(data_dir: Path) -> Path:
    return Path(data_dir) / SEEN_FILE


def seen_ids(data_dir: Path) -> set[str]:
    try:
        data = json.loads(_seen_path(data_dir).read_text(encoding="utf-8"))
        return {str(x) for x in data} if isinstance(data, list) else set()
    except (OSError, ValueError):
        return set()


def mark_seen(data_dir: Path, ann_id: str) -> None:
    ids = sorted(seen_ids(data_dir) | {ann_id})[-50:]
    try:
        path = _seen_path(data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(ids), encoding="utf-8")
    except OSError:
        pass


def pending(data_dir: Path, lang: str, timeout: float = 8) -> Announcement | None:
    """Ağdan alır; daha önce gösterilmemiş uygun bir duyuru varsa döndürür. Hata → None."""
    try:
        ann = parse(fetch(timeout), lang)
    except Exception:  # noqa: BLE001 — duyuru hiçbir zaman uygulamayı bozmamalı
        return None
    if ann is None or ann.id in seen_ids(data_dir):
        return None
    return ann
