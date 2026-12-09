"""☁ Bulut senkronu: kartlar (apps.json) ve ortak ayarlar bir klasör üzerinden bilgisayarlar arasında eşitlenir.

Klasör OneDrive / Dropbox / Google Drive / Syncthing gibi bir eşitleme klasörü ya da iki işletim sisteminin
ortak diski olabilir. İçinde:
    custom-launcher-sync/apps.json        kartlar ve gruplar
    custom-launcher-sync/settings.json    yalnızca bilgisayardan bağımsız ayarlar (SHARED_KEYS)
    custom-launcher-sync/meta.json        {"device": ..., "time": ..., "hash": ...}

Kural: en son değiştiren kazanır. Yerel dosyanın üzerine yazmadan önce launcher'ın olağan yedeği alınır.
Diskler, port, eşleşme anahtarı gibi bilgisayara özgü ayarlar hiçbir zaman eşitlenmez.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import time
from dataclasses import dataclass
from pathlib import Path

from .config import atomic_write_json

FOLDER = "custom-launcher-sync"
SHARED_KEYS = ("theme", "accent", "view", "sort", "card_scale", "font_scale", "animations", "protondb",
               "saved_filters", "collections", "game_mode_close", "game_mode_power", "perf_stats", "background",
               "home_dashboard", "hltb", "language")


def device_name() -> str:
    return platform.node() or "pc"


def _digest(apps: dict, shared: dict) -> str:
    blob = json.dumps([apps, shared], sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


def shared_settings(settings_raw: dict) -> dict:
    return {k: settings_raw[k] for k in SHARED_KEYS if k in settings_raw}


@dataclass
class Remote:
    apps: dict
    shared: dict
    device: str
    time: float
    hash: str


def read_remote(sync_dir: Path) -> Remote | None:
    base = sync_dir / FOLDER
    try:
        apps = json.loads((base / "apps.json").read_text(encoding="utf-8"))
        meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
        try:
            shared = json.loads((base / "settings.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            shared = {}
    except (OSError, ValueError):
        return None
    if not isinstance(apps, dict) or not isinstance(meta, dict) or not isinstance(shared, dict):
        return None
    return Remote(apps, shared, str(meta.get("device", "?")), float(meta.get("time", 0)), str(meta.get("hash", "")))


def push(sync_dir: Path, apps: dict, settings_raw: dict, now: float | None = None) -> str:
    """Yerel durumu klasöre yazar; özetini döndürür."""
    base = sync_dir / FOLDER
    base.mkdir(parents=True, exist_ok=True)
    shared = shared_settings(settings_raw)
    digest = _digest(apps, shared)
    atomic_write_json(base / "apps.json", apps)
    atomic_write_json(base / "settings.json", shared)
    atomic_write_json(base / "meta.json", {"device": device_name(), "time": now or time.time(), "hash": digest,
                                           "pid": os.getpid()})
    return digest


def decide(remote: Remote | None, local_apps: dict, local_settings: dict, last_synced: str) -> str:
    """'push' | 'pull' | 'none'.

    last_synced: bu bilgisayarın son eşitlediği özet. Uzak özet farklıysa ve yerel değişmemişse çekilir;
    yerel değişmişse (uzak değişmemişse) gönderilir; ikisi de değişmişse en yeni kazanır → çekilir ve
    yerel önceki hâl yedekte kalır.
    """
    local = _digest(local_apps, shared_settings(local_settings))
    if remote is None:
        return "push"
    if remote.hash == local:
        return "none"
    remote_changed = remote.hash != last_synced
    local_changed = local != last_synced
    if remote_changed and not local_changed:
        return "pull"
    if local_changed and not remote_changed:
        return "push"
    return "pull" if remote_changed else "push"


def merged_settings(local_settings: dict, remote: Remote) -> dict:
    out = dict(local_settings)
    for k in SHARED_KEYS:
        if k in remote.shared:
            out[k] = remote.shared[k]
    return out


def local_digest(apps: dict, settings_raw: dict) -> str:
    return _digest(apps, shared_settings(settings_raw))
