"""Oynama süresi (mixin): Steam'in oynama kayıtlarını arka planda okur, kartlarda ve sıralamada kullanır."""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QTimer, Signal

from ..core import playtime
from ..core.covers import steam_appid_of

REFRESH_MS = 10 * 60 * 1000   # Steam kaydı oyun kapanınca güncellenir; 10 dakikada bir yeniden oku


class _PlaySignals(QObject):
    loaded = Signal(object)   # {appid: SteamPlay}


class PlaytimeMixin:
    def _setup_playtime(self) -> None:
        self._steam_play: dict = {}
        self._play_sig = _PlaySignals(self)
        self._play_sig.loaded.connect(self._on_steam_play)
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._load_steam_play)
        self._play_timer.start(REFRESH_MS)
        self._load_steam_play()

    def _load_steam_play(self) -> None:
        os_name = self.ctx.os_name
        threading.Thread(target=lambda: self._play_sig.loaded.emit(playtime.load_steam(os_name)),
                         daemon=True, name="steam-playtime").start()

    def _on_steam_play(self, data: dict) -> None:
        if data == self._steam_play:
            return
        self._steam_play = data
        for item_id, card in getattr(self, "cards", {}).items():
            card.set_stats(self.ctx.history.get(item_id), self.play_info(item_id))
        if self.ctx.settings.sort in ("playtime", "recent", "forgotten"):
            self._apply_filters()

    def steam_appid(self, item_id: str) -> str | None:
        item = self.ctx.items_by_id.get(item_id)
        profile = item.profile_for(self.ctx.os_name) if item else None
        return steam_appid_of(profile.target) if profile else None

    def play_info(self, item_id: str) -> playtime.PlayInfo:
        stats = self.ctx.history.get(item_id)
        appid = self.steam_appid(item_id)
        steam = getattr(self, "_steam_play", {}).get(appid) if appid else None
        return playtime.combine(stats.total_runtime_s, stats.last_run_dt, steam)
