"""Oynama süresi: Steam'in kendi kaydı + launcher'ın kullanım geçmişi.

Steam, her kullanıcı için `Steam/userdata/<id>/config/localconfig.vdf` dosyasında oyun başına toplam
oynama süresini (dakika), son iki haftayı ve son oynanma zamanını tutar. İnternet ya da Steam Web API
anahtarı gerekmez; dosya yalnızca okunur. Launcher Steam oyunlarını `steam://` ile açtığı için kendi
ölçtüğü süre bu oyunlarda ~0'dır; bu yüzden ikisinin büyüğü kullanılır.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class SteamPlay:
    minutes: int = 0
    recent_minutes: int = 0      # son iki hafta
    last_played: datetime | None = None


@dataclass
class PlayInfo:
    seconds: float = 0.0
    last_played: datetime | None = None
    recent_minutes: int = 0
    from_steam: bool = False


def _get_ci(d: dict, key: str):
    """VDF anahtarları büyük/küçük harf tutarsız olabilir (apps / Apps)."""
    if key in d:
        return d[key]
    low = key.lower()
    return next((v for k, v in d.items() if k.lower() == low), None)


def _int(value) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def parse_localconfig(text: str) -> dict[str, SteamPlay]:
    from .games import parse_vdf

    node = parse_vdf(text)
    for key in ("UserLocalConfigStore", "Software", "Valve", "Steam", "apps"):
        node = _get_ci(node, key) if isinstance(node, dict) else None
        if not isinstance(node, dict):
            return {}
    out: dict[str, SteamPlay] = {}
    for appid, data in node.items():
        if not appid.isdigit() or not isinstance(data, dict):
            continue
        last = _int(_get_ci(data, "LastPlayed"))
        play = SteamPlay(_int(_get_ci(data, "Playtime")), _int(_get_ci(data, "Playtime2wks")),
                         datetime.fromtimestamp(last) if last > 0 else None)
        if play.minutes or play.last_played:
            out[appid] = play
    return out


def merge(into: dict[str, SteamPlay], other: dict[str, SteamPlay]) -> dict[str, SteamPlay]:
    """Aynı bilgisayardaki birden çok Steam hesabı: en büyük süre, en yeni tarih."""
    for appid, p in other.items():
        cur = into.get(appid)
        if cur is None:
            into[appid] = p
            continue
        cur.minutes = max(cur.minutes, p.minutes)
        cur.recent_minutes = max(cur.recent_minutes, p.recent_minutes)
        if p.last_played and (cur.last_played is None or p.last_played > cur.last_played):
            cur.last_played = p.last_played
    return into


def localconfig_files(os_name: str) -> list[Path]:
    from .games import steam_roots

    files: list[Path] = []
    for root in steam_roots(os_name, {}):
        files.extend(sorted((root / "userdata").glob("*/config/localconfig.vdf")))
    return files


def load_steam(os_name: str) -> dict[str, SteamPlay]:
    """Bu bilgisayardaki tüm Steam hesaplarının oynama kayıtları (appid → SteamPlay). Hata vermez."""
    out: dict[str, SteamPlay] = {}
    try:
        files = localconfig_files(os_name)
    except OSError:
        return out
    for path in files:
        try:
            merge(out, parse_localconfig(path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return out


def combine(runtime_s: float, last_run: datetime | None, steam: SteamPlay | None) -> PlayInfo:
    info = PlayInfo(runtime_s or 0.0, last_run)
    if steam is not None:
        if steam.minutes * 60 > info.seconds:
            info.seconds = steam.minutes * 60
            info.from_steam = True
        if steam.last_played and (info.last_played is None or steam.last_played > info.last_played):
            info.last_played = steam.last_played
        info.recent_minutes = steam.recent_minutes
    return info


def format_hours(seconds: float, lang: str = "tr") -> str:
    hours = seconds / 3600
    unit = "h" if lang == "en" else "sa"
    if hours >= 10:
        return f"{hours:.0f} {unit}"
    if hours >= 1:
        return f"{hours:.1f} {unit}".replace(".", "," if lang != "en" else ".")
    return f"{max(1, round(seconds / 60))} {'min' if lang == 'en' else 'dk'}"
