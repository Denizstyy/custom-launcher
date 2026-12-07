"""v1.6 özellikleri (mixin): başlatma öncesi kontroller ve bağımlılıklar, günlük süre sınırı,
launcher dışında açılmış uygulamalar, ProtonDB rozeti, saat farkı düzeltmesi, bildirim geçmişi,
kayıtlı filtreler, sunucu konsolu.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QInputDialog, QListWidgetItem, QMenu, QMessageBox, QToolButton

from .. import strings as T
from ..core import system
from ..core.covers import steam_appid_of
from ..core.errors import LauncherError
from ..core.protondb import ProtonDBCache
from .dialogs import show_error


class _V16Signals(QObject):
    protondb = Signal(str, str)        # öğe, seviye
    external = Signal(object)          # {öğe: pid}
    network = Signal(str, bool)        # öğe, internet var mı


class V16Mixin:
    # ================================================================== #
    # Kurulum
    # ================================================================== #
    def _setup_v16(self) -> None:
        self._v16 = _V16Signals()
        self._v16.protondb.connect(self._on_protondb)
        self._v16.external.connect(self._on_external)
        self._v16.network.connect(self._on_network_checked)
        self._external: dict[str, int] = {}
        self._deps_waiting: dict[str, float] = {}   # öğe → bekleme başlangıcı
        self._skip_prelaunch: set[str] = set()
        self._limit_warned: set[str] = set()
        self._run_started: dict[str, float] = {}
        self._notifications: list[tuple[str, str, str]] = []
        self._protondb = ProtonDBCache(self.ctx.data_dir / "protondb.json")
        self._ext_timer = QTimer(self)
        self._ext_timer.timeout.connect(self._scan_external)
        self._ext_timer.start(6000)
        self._deps_timer = QTimer(self)
        self._deps_timer.timeout.connect(self._check_deps)
        self._deps_timer.start(700)
        QTimer.singleShot(2500, self._load_protondb)

    def _build_bell(self) -> QToolButton:
        bell = QToolButton()
        bell.setObjectName("BellButton")
        bell.setText("🔔")
        bell.setToolTip(T.BELL_TIP)
        bell.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.bell_menu = QMenu(bell)
        self.bell_menu.aboutToShow.connect(self._fill_bell)
        bell.setMenu(self.bell_menu)
        return bell

    # ================================================================== #
    # Bildirim geçmişi (#13)
    # ================================================================== #
    def remember_notification(self, title: str, text: str) -> None:
        self._notifications.insert(0, (datetime.now().strftime("%H:%M"), title, text))
        del self._notifications[50:]
        self.bell_btn.setText(f"🔔 {min(len(self._notifications), 99)}")
        self.bell_btn.setProperty("unread", "true")
        self.bell_btn.style().unpolish(self.bell_btn)
        self.bell_btn.style().polish(self.bell_btn)

    def _fill_bell(self) -> None:
        m = self.bell_menu
        m.clear()
        if not self._notifications:
            m.addAction(T.BELL_EMPTY).setEnabled(False)
        for when, title, text in self._notifications[:25]:
            short = text if len(text) < 90 else text[:87] + "…"
            m.addAction(f"{when}  {title} — {short}").setEnabled(False)
        if self._notifications:
            m.addSeparator()
            m.addAction(T.BELL_CLEAR, self._clear_notifications)
        self.bell_btn.setProperty("unread", "false")
        self.bell_btn.style().unpolish(self.bell_btn)
        self.bell_btn.style().polish(self.bell_btn)

    def _clear_notifications(self) -> None:
        self._notifications.clear()
        self.bell_btn.setText("🔔")

    # ================================================================== #
    # Başlatma öncesi: süre sınırı, internet, önce kapat, bağımlılıklar
    # ================================================================== #
    def prelaunch_ok(self, item_id: str) -> bool:
        """request_start başında çağrılır. False → başlatma ertelendi veya engellendi."""
        if item_id in self._skip_prelaunch:
            self._skip_prelaunch.discard(item_id)
            return True
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return False
        # Günlük süre sınırı (#28)
        if item.daily_limit_minutes:
            used = self._used_today(item_id)
            if used >= item.daily_limit_minutes * 60:
                show_error(self, item.name, LauncherError(
                    T.LIMIT_REACHED_TITLE, T.LIMIT_REACHED.format(m=item.daily_limit_minutes),
                    T.LIMIT_HINT, code="daily_limit"))
                return False
        # Önce kapatılacak öğeler (#26)
        for other in item.close_before:
            if self.ctx.runner.is_running(other):
                self.log_panel.append(item_id, "info", T.CLOSE_BEFORE.format(n=self._name(other)))
                self.ctx.runner.stop(other)
        # İnternet gerekli mi (#29) — arka planda denetlenir, sonuç gelince devam edilir
        if item.requires_network:
            self.statusBar().showMessage(T.NET_CHECKING, 3000)
            threading.Thread(target=lambda: self._v16.network.emit(item_id, system.internet_available()),
                             daemon=True).start()
            return False
        return self._start_deps(item)

    def _on_network_checked(self, item_id: str, ok: bool) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        if not ok:
            show_error(self, item.name, LauncherError(T.NET_TITLE, T.NET_TEXT, T.NET_HINT, code="offline"))
            return
        if self._start_deps(item):
            self._skip_prelaunch.add(item_id)
            self.request_start(item_id)

    def _start_deps(self, item) -> bool:
        """Bağımlılıklar (#30): çalışmıyorlarsa önce onları başlatır; hazır olunca öğe kendiliğinden başlar."""
        if hasattr(self, "_vr_ready") and not self._vr_ready(item):
            return False  # VR çalışma ortamı açılıyor; hazır olunca buraya geri dönülür
        missing = [d for d in item.requires if d in self.ctx.items_by_id and not self.ctx.runner.is_running(d)]
        if not missing:
            return True
        for dep in missing:
            self.log_panel.append(item.id, "info", T.DEPS_STARTING.format(n=self._name(dep)))
            self._skip_prelaunch.add(dep)
            self.request_start(dep)
            self._skip_prelaunch.discard(dep)  # başlatılamadıysa bayrak sonraki el ile başlatmaya sızmasın
        self._deps_waiting[item.id] = time.monotonic()
        self.statusBar().showMessage(T.DEPS_WAITING.format(n=item.name), 5000)
        return False

    def _check_deps(self) -> None:
        for item_id, since in list(self._deps_waiting.items()):
            item = self.ctx.items_by_id.get(item_id)
            if item is None:
                self._deps_waiting.pop(item_id, None)
                continue
            ready = all(self.ctx.runner.is_running(d) and self._dep_healthy(d) for d in item.requires
                        if d in self.ctx.items_by_id)
            if ready:
                self._deps_waiting.pop(item_id, None)
                self._skip_prelaunch.add(item_id)
                QTimer.singleShot(800, lambda i=item_id: self.request_start(i))
            elif time.monotonic() - since > 60:
                self._deps_waiting.pop(item_id, None)
                show_error(self, item.name, LauncherError(T.DEPS_TIMEOUT_TITLE, T.DEPS_TIMEOUT, code="deps"))

    def _dep_healthy(self, dep_id: str) -> bool:
        dep = self.ctx.items_by_id.get(dep_id)
        prof = dep.profile_for(self.ctx.os_name) if dep else None
        if not prof or not prof.health:
            return True  # sağlık kontrolü yoksa çalışıyor olması yeterli
        card = self.cards.get(dep_id)
        return bool(card and card.health_badge.property("health") == "ok" and card.health_badge.isVisible())

    def _name(self, item_id: str) -> str:
        item = self.ctx.items_by_id.get(item_id)
        return item.name if item else item_id

    # ================================================================== #
    # Günlük süre sınırı (#28)
    # ================================================================== #
    def _used_today(self, item_id: str) -> float:
        today = self.ctx.history.daily(1)[-1][1].get(item_id, 0.0)
        if item_id in self._run_started:
            today += time.monotonic() - self._run_started[item_id]
        return today

    def _enforce_limits(self) -> None:
        for item_id in self.ctx.runner.running_ids():
            item = self.ctx.items_by_id.get(item_id)
            if not item or not item.daily_limit_minutes:
                continue
            used = self._used_today(item_id)
            limit = item.daily_limit_minutes * 60
            if used >= limit:
                self.log_panel.append(item_id, "error", T.LIMIT_STOPPING.format(m=item.daily_limit_minutes))
                self.notify(item.name, T.LIMIT_STOPPING.format(m=item.daily_limit_minutes), error=True)
                self.ctx.runner.stop(item_id)
            elif used >= limit - 300 and item_id not in self._limit_warned:
                self._limit_warned.add(item_id)
                self.notify(item.name, T.LIMIT_WARN.format(m=max(1, int((limit - used) // 60))), error=True)

    # ================================================================== #
    # Launcher dışında açılmış uygulamalar (#33)
    # ================================================================== #
    def _scan_external(self) -> None:
        if not self.ctx.settings.detect_external:
            return
        targets = {}
        for item in self.ctx.items:
            if self.ctx.runner.is_running(item.id):
                continue
            path = self._resolve_target(item)
            if path and os.path.isabs(path) and os.path.basename(path) not in ("steam", "flatpak", "env", "xdg-open"):
                targets[item.id] = path
        own = {pid for pid in (self.ctx.runner.pid_of(i) for i in self.ctx.runner.running_ids()) if pid}
        threading.Thread(target=lambda: self._v16.external.emit(system.find_external(targets, own)),
                         daemon=True, name="external-scan").start()

    def _on_external(self, found: dict) -> None:
        for item_id, card in self.cards.items():
            pid = found.get(item_id)
            if (pid is None) != (item_id not in self._external) or self._external.get(item_id) != pid:
                card.set_external(pid)
        self._external = dict(found)

    # ================================================================== #
    # ProtonDB (#49)
    # ================================================================== #
    def _load_protondb(self) -> None:
        if self.ctx.os_name != "linux" or not self.ctx.settings.protondb:
            return
        wanted = {}
        for item in self.ctx.items:
            for prof in item.profiles.values():
                appid = steam_appid_of(prof.target)
                if appid:
                    wanted[item.id] = appid
                    break
        for item_id, appid in wanted.items():
            cached = self._protondb.get(appid)
            if cached:
                self._on_protondb(item_id, cached)
        tried = getattr(self, "_protondb_tried", set())
        self._protondb_tried = tried
        missing = {i: a for i, a in wanted.items() if not self._protondb.get(a) and a not in tried}
        tried.update(missing.values())
        if not missing:
            return

        def work() -> None:
            for item_id, appid in missing.items():
                tier = self._protondb.fetch(appid)
                if tier:
                    self._v16.protondb.emit(item_id, tier)

        threading.Thread(target=work, daemon=True, name="protondb").start()

    def _on_protondb(self, item_id: str, tier: str) -> None:
        card = self.cards.get(item_id)
        if card:
            card.set_protondb(tier)

    # ================================================================== #
    # Saat farkı (#45)
    # ================================================================== #
    def fix_clock(self) -> None:
        state, problem = system.clock_status()
        text = {"linux_utc": T.CLOCK_LINUX_UTC, "linux_local": T.CLOCK_LINUX_LOCAL,
                "windows_utc": T.CLOCK_WIN_UTC, "windows_local": T.CLOCK_WIN_LOCAL}.get(state, T.CLOCK_UNKNOWN)
        if not problem:
            QMessageBox.information(self, T.CLOCK_TITLE, text)
            return
        if QMessageBox.question(self, T.CLOCK_TITLE, text + "\n\n" + T.CLOCK_CONFIRM) == QMessageBox.StandardButton.Yes:
            self.ctx.runner.run_utility("clock", system.clock_fix_command())

    # ================================================================== #
    # Kayıtlı filtreler (#7)
    # ================================================================== #
    def _refresh_saved_filters(self) -> None:
        lst = self.filter_list
        lst.clear()
        for idx, f in enumerate(self.ctx.settings.saved_filters):
            row = QListWidgetItem(f"⌕  {f.get('name', '?')}")
            row.setData(Qt.ItemDataRole.UserRole, idx)
            lst.addItem(row)
        self.filter_title.setVisible(True)
        lst.setVisible(bool(self.ctx.settings.saved_filters))
        lst.setFixedHeight(min(34 * max(len(self.ctx.settings.saved_filters), 1), 170))

    def save_current_filter(self) -> None:
        name, ok = QInputDialog.getText(self, T.FILTER_SAVE, T.FILTER_NAME)
        if not ok or not name.strip():
            return
        entry = {"name": name.strip(), "search": self.search.text(), "category": self.category_filter,
                 "tags": sorted(self.tag_filter), "favorites": self.fav_btn.isChecked()}
        filters = [f for f in self.ctx.settings.saved_filters if f.get("name") != entry["name"]] + [entry]
        self._set_view_setting("saved_filters", filters)
        self._refresh_saved_filters()

    def apply_saved_filter(self, row: QListWidgetItem) -> None:
        idx = row.data(Qt.ItemDataRole.UserRole)
        f = self.ctx.settings.saved_filters[idx]
        self.category_filter = f.get("category")
        self.tag_filter = set(f.get("tags") or [])
        self.fav_btn.setChecked(bool(f.get("favorites")))
        self._rebuild_sidebar()
        self.search.setText(f.get("search", ""))
        self._apply_filters()

    def _saved_filter_menu(self, pos) -> None:
        row = self.filter_list.itemAt(pos)
        if row is None:
            return
        menu = QMenu(self)
        idx = row.data(Qt.ItemDataRole.UserRole)
        menu.addAction(T.MENU_DELETE, lambda: (
            self._set_view_setting("saved_filters", [f for n, f in enumerate(self.ctx.settings.saved_filters) if n != idx]),
            self._refresh_saved_filters()))
        menu.exec(self.filter_list.mapToGlobal(pos))

    # ================================================================== #
    # Sunucu konsolu (#36)
    # ================================================================== #
    def send_console(self, item_id: str, text: str) -> None:
        if not self.ctx.runner.send_input(item_id, text):
            self.statusBar().showMessage(T.CONSOLE_FAILED, 4000)

    def _update_console(self) -> None:
        item_id = self.log_panel.current_item()
        self.log_panel.set_console_enabled(bool(item_id) and self.ctx.runner.is_interactive(item_id))
