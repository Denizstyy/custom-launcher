"""Mağaza bilgileri: Steam güncelleme durumu, HowLongToBeat süreleri, Steam başarımları (Qt'den bağımsız).

* Güncelleme: Steam kütüphanesindeki appmanifest_<id>.acf → StateFlags (ağ gerekmez).
* HowLongToBeat: herkese açık arama uç noktası (resmi API yok; site değişirse sessizce boş döner).
* Başarımlar: Steam Web API (kullanıcının kendi API anahtarı + SteamID64 gerekir; profil "herkese açık" olmalı).

Ağdan gelen sonuçlar data/storeinfo.json içinde önbelleklenir (HLTB 30 gün, başarımlar 6 saat).
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .. import __version__
from .config import atomic_write_json
from .games import parse_vdf, steam_roots

USER_AGENT = f"Mozilla/5.0 (custom-launcher/{__version__})"

# appmanifest StateFlags bitleri
SF_UPDATE_REQUIRED = 2
SF_FULLY_INSTALLED = 4
SF_UPDATING = 256 | 512 | 1024 | 1048576  # UpdateRunning / UpdatePaused / UpdateStarted / Downloading


# --------------------------------------------------------------------------- #
# Steam güncelleme durumu
# --------------------------------------------------------------------------- #
def steam_libraries(os_name: str, drives: dict) -> list[Path]:
    libs: list[Path] = []
    for root in steam_roots(os_name, drives):
        found = {root / "steamapps"}
        try:
            vdf = parse_vdf((root / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace"))
            for entry in (vdf.get("libraryfolders") or {}).values():
                if isinstance(entry, dict) and entry.get("path"):
                    found.add(Path(entry["path"]) / "steamapps")
        except OSError:
            pass
        libs += [p for p in found if p.is_dir()]
    return libs


def update_state(flags: int) -> str | None:
    """'updating' | 'update' | None (güncel ya da bilinmiyor)."""
    if flags & SF_UPDATING:
        return "updating"
    if flags & SF_UPDATE_REQUIRED:
        return "update"
    return None


def steam_update_states(appids: set[str], libraries: list[Path]) -> dict[str, str]:
    """appid → 'update' | 'updating' (yalnızca güncel olmayanlar)."""
    out: dict[str, str] = {}
    for lib in libraries:
        for appid in appids:
            manifest = lib / f"appmanifest_{appid}.acf"
            try:
                state = parse_vdf(manifest.read_text(encoding="utf-8", errors="replace")).get("AppState", {})
                flags = int(state.get("StateFlags", "0"))
            except (OSError, ValueError, AttributeError):
                continue
            st = update_state(flags)
            if st:
                out[appid] = st
    return out


# --------------------------------------------------------------------------- #
# Önbellek
# --------------------------------------------------------------------------- #
class InfoCache:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._data = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self._data = {}

    def get(self, key: str, max_age: float) -> dict | None:
        with self._lock:
            entry = self._data.get(key)
        if isinstance(entry, dict) and time.time() - float(entry.get("t", 0)) < max_age:
            return entry.get("v")
        return None

    def put(self, key: str, value) -> None:
        with self._lock:
            self._data[key] = {"t": time.time(), "v": value}
            try:
                atomic_write_json(self.path, self._data)
            except OSError:
                pass


# --------------------------------------------------------------------------- #
# HowLongToBeat
# --------------------------------------------------------------------------- #
HLTB_BASE = "https://howlongtobeat.com"
HLTB_MAX_AGE = 30 * 86400


@dataclass
class Hltb:
    name: str
    main: float        # saat
    extra: float
    complete: float
    game_id: int = 0

    def text(self) -> str:
        return f"{self.main:g}" if self.main else "?"


def _norm(name: str) -> str:
    name = re.sub(r"[™®©:'’.,!\-–—]", " ", name.casefold())
    return " ".join(name.split())


def parse_hltb(data: dict, name: str) -> Hltb | None:
    """Arama yanıtından adı en iyi eşleşen oyun (süreler saniye → saat)."""
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not rows:
        return None
    want = _norm(name)

    def score(r: dict) -> tuple:
        n = _norm(str(r.get("game_name", "")))
        return (n != want, not n.startswith(want), abs(len(n) - len(want)))

    best = min((r for r in rows if isinstance(r, dict)), key=score, default=None)
    if best is None:
        return None
    hours = lambda k: round(float(best.get(k) or 0) / 3600, 1)  # noqa: E731
    h = Hltb(str(best.get("game_name", name)), hours("comp_main"), hours("comp_plus"), hours("comp_100"),
             int(best.get("game_id") or 0))
    return h if (h.main or h.extra or h.complete) else None


def _http(url: str, data: bytes | None = None, headers: dict | None = None, timeout: float = 12) -> bytes:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — sabit https adresleri
        return resp.read(2_000_000)


def _hltb_endpoint() -> str:
    """Site arama yolunu (ör. /api/s/abc123) ara sıra değiştirir; ana sayfanın betiğinden okunur."""
    html = _http(HLTB_BASE + "/").decode("utf-8", "replace")
    for script in re.findall(r'src="(/_next/static/chunks/pages/_app-[^"]+\.js)"', html):
        js = _http(HLTB_BASE + script).decode("utf-8", "replace")
        m = re.search(r'fetch\(\s*["\']/api/(\w+)/["\']\s*\.concat\(\s*["\'](\w+)["\']\s*\)', js) or \
            re.search(r'["\']/api/(\w+)/["\']\.concat\(["\'](\w+)["\']\)', js)
        if m:
            return f"/api/{m.group(1)}/{m.group(2)}"
    return "/api/search"


def fetch_hltb(name: str) -> Hltb | None:
    body = {"searchType": "games", "searchTerms": name.split(), "searchPage": 1, "size": 20,
            "searchOptions": {"games": {"userId": 0, "platform": "", "sortCategory": "popular", "rangeCategory": "main",
                                        "rangeTime": {"min": 0, "max": 0}, "gameplay": {"perspective": "", "flow": "",
                                        "genre": ""}, "modifier": ""}, "users": {"sortCategory": "postcount"},
                              "filter": "", "sort": 0, "randomizer": 0}}
    headers = {"Content-Type": "application/json", "Referer": HLTB_BASE + "/", "Origin": HLTB_BASE}
    try:
        endpoint = _hltb_endpoint()
        raw = _http(HLTB_BASE + endpoint, json.dumps(body).encode(), headers)
        return parse_hltb(json.loads(raw), name)
    except Exception:  # noqa: BLE001 — resmi olmayan uç nokta; hata olursa bilgi gösterilmez
        return None


def hltb_cached(cache: InfoCache, name: str, fetch=fetch_hltb) -> Hltb | None:
    key = "hltb:" + _norm(name)
    hit = cache.get(key, HLTB_MAX_AGE)
    if hit is not None:
        return Hltb(**hit) if hit else None
    h = fetch(name)
    cache.put(key, h.__dict__ if h else {})
    return h


# --------------------------------------------------------------------------- #
# Steam başarımları
# --------------------------------------------------------------------------- #
ACH_MAX_AGE = 6 * 3600
STEAM_API = "https://api.steampowered.com"


@dataclass
class Achievements:
    done: int
    total: int

    @property
    def percent(self) -> int:
        return round(100 * self.done / self.total) if self.total else 0


def parse_achievements(data: dict) -> Achievements | None:
    stats = data.get("playerstats") if isinstance(data, dict) else None
    if not isinstance(stats, dict) or not stats.get("success", True):
        return None
    rows = stats.get("achievements")
    if not isinstance(rows, list) or not rows:
        return None
    return Achievements(sum(1 for a in rows if isinstance(a, dict) and a.get("achieved")), len(rows))


def fetch_achievements(appid: str, key: str, steamid: str) -> Achievements | None:
    if not (key and steamid.isdigit() and appid.isdigit()):
        return None
    q = urllib.parse.urlencode({"appid": appid, "key": key, "steamid": steamid})
    try:
        raw = _http(f"{STEAM_API}/ISteamUserStats/GetPlayerAchievements/v1/?{q}")
        return parse_achievements(json.loads(raw))
    except urllib.error.HTTPError as exc:
        if exc.code == 400:  # başarımı olmayan oyun ya da gizli profil
            return None
        raise
    except (OSError, ValueError):
        return None


def achievements_cached(cache: InfoCache, appid: str, key: str, steamid: str, fetch=fetch_achievements) -> Achievements | None:
    ck = f"ach:{steamid}:{appid}"
    hit = cache.get(ck, ACH_MAX_AGE)
    if hit is not None:
        return Achievements(**hit) if hit else None
    try:
        a = fetch(appid, key, steamid)
    except Exception:  # noqa: BLE001
        return None
    cache.put(ck, a.__dict__ if a else {})
    return a
