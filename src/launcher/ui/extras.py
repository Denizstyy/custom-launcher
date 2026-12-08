"""Ana pencereye v1.5 özellikleri (karıştırma sınıfı / mixin):

çoklu seçim + toplu işlemler (#17), klavye gezintisi (#2), geri al (#18), masaüstü bildirimleri (#14),
zamanlanmış başlatma (#27), pencereyi öne getirme (#32), Windows Hızlı Başlatma (#42),
disk doluluk uyarısı (#46), oyun kaydı yedekleme (#48), SteamGridDB kapakları (#69).
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import threading
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QToolButton,
)

from .. import strings as T
from ..core import covers, saves, system
from ..core.errors import LauncherError
from .dialogs import show_error


class _ExtraSignals(QObject):
    cover_done = Signal(str, object)   # öğe kimliği, Path | LauncherError


class ExtrasMixin:
    # ================================================================== #
    # Kurulum (MainWindow.__init__ içinden çağrılır)
    # ================================================================== #
    def _setup_extras(self) -> None:
        self._extra_sig = _ExtraSignals()
        self._extra_sig.cover_done.connect(self._on_cover_done)
        self._last_schedule_minute = ""
        self.schedule_timer = QTimer(self)
        self.schedule_timer.timeout.connect(self._schedule_tick)
        self.schedule_timer.start(15000)
        # Durum çubuğu: geri al butonu + sistem diski doluluğu
        self.undo_btn = QToolButton()
        self.undo_btn.setObjectName("UndoButton")
        self.undo_btn.clicked.connect(self.undo_last)
        self.undo_btn.hide()
        self.statusBar().insertPermanentWidget(0, self.undo_btn)  # geçici mesajlarla çakışmasın
        self.disk_label = QLabel()
        self.statusBar().addPermanentWidget(self.disk_label)
        QTimer.singleShot(3000, self._update_disk_label)  # tepsi hazır olduktan sonra (bildirim için)

    def _build_selection_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("SelectionBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 6, 8, 6)
        self.sel_label = QLabel()
        lay.addWidget(self.sel_label)
        lay.addStretch(1)
        for text, fn in ((T.SEL_START, self.bulk_start), (T.SEL_FAVORITE, lambda: self.bulk_favorite(True)),
                         (T.SEL_TAG, self.bulk_tag), (T.SEL_GROUP, self.bulk_group),
                         (T.SEL_COVERS, self.bulk_covers), (T.SEL_DELETE, self.bulk_delete),
                         (T.SEL_CLEAR, self.clear_selection)):
            btn = QPushButton(text)
            btn.clicked.connect(fn)
            lay.addWidget(btn)
        bar.hide()
        return bar

    # ================================================================== #
    # Çoklu seçim ve toplu işlemler (#17)
    # ================================================================== #
    def toggle_select(self, item_id: str) -> None:
        if item_id in self._selected:
            self._selected.discard(item_id)
        else:
            self._selected.add(item_id)
        card = self.cards.get(item_id)
        if card:
            card.set_selected(item_id in self._selected)
        self._update_selection_bar()

    def clear_selection(self) -> None:
        for item_id in list(self._selected):
            card = self.cards.get(item_id)
            if card:
                card.set_selected(False)
        self._selected.clear()
        self._update_selection_bar()

    def _update_selection_bar(self) -> None:
        if not hasattr(self, "selection_bar"):
            return
        self._selected &= set(self.ctx.items_by_id)
        self.selection_bar.setVisible(bool(self._selected))
        self.sel_label.setText(T.SEL_COUNT.format(n=len(self._selected)))

    def bulk_start(self) -> None:
        ids = [i for i in self._visible_order if i in self._selected]
        for n, item_id in enumerate(ids):
            QTimer.singleShot(n * 500, lambda i=item_id: self.request_start(i))

    def bulk_favorite(self, on: bool) -> None:
        ids = set(self._selected)
        self._config_write(lambda: self.ctx.config.bulk_update(ids, lambda r: r.__setitem__("favorite", on), "favorite"))

    def bulk_tag(self) -> None:
        tag, ok = QInputDialog.getText(self, T.SEL_TAG, T.SEL_TAG_PROMPT)
        tag = tag.strip().lstrip("#")
        if not ok or not tag:
            return

        def add(raw: dict) -> None:
            tags = raw.setdefault("tags", [])
            if tag not in tags:
                tags.append(tag)

        ids = set(self._selected)
        self._config_write(lambda: self.ctx.config.bulk_update(ids, add, "tag"))

    def bulk_group(self) -> None:
        names = [g.name for g in self.ctx.groups] + [T.SEL_NEW_GROUP]
        choice, ok = QInputDialog.getItem(self, T.SEL_GROUP, T.SEL_GROUP_PROMPT, names, 0, False)
        if not ok:
            return
        ids = [i for i in self._visible_order if i in self._selected]
        if choice == T.SEL_NEW_GROUP:
            name, ok = QInputDialog.getText(self, T.SEL_GROUP, T.ED_NAME)
            if ok and name.strip():
                self._config_write(lambda: self.ctx.config.save_group({"name": name.strip(), "items": ids}))
            return
        group = next(g for g in self.ctx.groups if g.name == choice)
        raw = self.ctx.config.raw_group(group.id) or {}
        raw["items"] = list(dict.fromkeys([*raw.get("items", []), *ids]))
        self._config_write(lambda: self.ctx.config.save_group(raw, group.id))

    def bulk_delete(self) -> None:
        ids = set(self._selected)
        answer = QMessageBox.question(self, T.DEL_TITLE, T.SEL_DELETE_CONFIRM.format(n=len(ids)))
        if answer == QMessageBox.StandardButton.Yes and self._config_write(lambda: self.ctx.config.delete_items(ids)):
            self._selected.clear()
            self._update_selection_bar()

    def bulk_covers(self) -> None:
        for n, item_id in enumerate([i for i in self._visible_order if i in self._selected]):
            QTimer.singleShot(n * 400, lambda i=item_id: self.fetch_cover(i, quiet=True))

    # ================================================================== #
    # Klavye ile gezinme (#2)
    # ================================================================== #
    def handle_nav_key(self, event: QKeyEvent) -> bool:
        """Kartlar arasında ok tuşlarıyla gezinme. İşlendiyse True."""
        key = event.key()
        order = self._visible_order
        if not order:
            return False
        if self.focusWidget() in (self.search,) and key not in (Qt.Key.Key_Down,):
            return False
        if isinstance(self.focusWidget(), QLineEdit) and self.focusWidget() is not self.search:
            return False
        idx = order.index(self._focus_id) if self._focus_id in order else -1
        step = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1,
                Qt.Key.Key_Down: self._cols, Qt.Key.Key_Up: -self._cols}.get(key)
        if step is not None:
            new = 0 if idx < 0 else max(0, min(len(order) - 1, idx + step))
            if self.focusWidget() is self.search:
                self.scroll.setFocus()
            self._set_focus_card(order[new])
            return True
        if idx < 0:
            return False
        item_id = order[idx]
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.activate_item(item_id)
        elif key == Qt.Key.Key_Space:
            self.toggle_select(item_id)
        elif key == Qt.Key.Key_Delete:
            if self._selected:
                self.bulk_delete()
            else:
                self.delete_item(item_id)
        elif key in (Qt.Key.Key_F2, Qt.Key.Key_E):
            self.edit_item(item_id)
        elif key == Qt.Key.Key_F:
            item = self.ctx.items_by_id.get(item_id)
            if item:
                self.toggle_favorite(item_id, not item.favorite)
        elif key == Qt.Key.Key_Escape:
            self._set_focus_card(None)
            self.clear_selection()
        else:
            return False
        return True

    def _set_focus_card(self, item_id: str | None) -> None:
        if self._focus_id and self._focus_id in self.cards:
            self.cards[self._focus_id].set_focused(False)
        self._focus_id = item_id
        if item_id and item_id in self.cards:
            card = self.cards[item_id]
            card.set_focused(True)
            self.scroll.ensureWidgetVisible(card, 20, 20)

    def activate_item(self, item_id: str) -> None:
        """Çift tık / Enter: çalışıyorsa penceresini öne getir, değilse başlat (#32)."""
        if self.ctx.runner.is_running(item_id):
            self.focus_item_window(item_id)
        elif item_id in getattr(self, "_external", {}):
            pid = self._external[item_id]
            if not system.focus_process_window(pid):
                self.statusBar().showMessage(T.EXT_TIP.format(p=pid), 5000)
        else:
            self.request_start(item_id)

    # ================================================================== #
    # Geri al (#18)
    # ================================================================== #
    def _show_undo(self) -> None:
        if self.ctx.config.can_undo:
            label = {"add": T.UNDO_ADD, "edit": T.UNDO_EDIT, "delete": T.UNDO_DELETE, "move": T.UNDO_MOVE,
                     "group": T.UNDO_GROUP, "favorite": T.UNDO_FAVORITE, "tag": T.UNDO_TAG}.get(
                self.ctx.config.undo_label, T.UNDO_GENERIC)
            self.undo_btn.setText(f"↶ {T.UNDO_BTN.format(a=label)}  (Ctrl+Z)")
            self.undo_btn.show()
            QTimer.singleShot(15000, self.undo_btn.hide)

    def undo_last(self) -> None:
        try:
            label = self.ctx.config.undo()
        except (OSError, ValueError) as exc:
            show_error(self, "apps.json", LauncherError(T.BK_FAILED, str(exc)))
            return
        if label is None:
            self.statusBar().showMessage(T.UNDO_NOTHING, 3000)
            return
        self.reload_config()
        self.statusBar().showMessage(T.UNDO_DONE, 4000)
        self.undo_btn.setVisible(self.ctx.config.can_undo)

    # ================================================================== #
    # Bildirimler (#14)
    # ================================================================== #
    def notify(self, title: str, text: str, error: bool = False) -> None:
        if hasattr(self, "remember_notification"):
            self.remember_notification(title, text)  # bildirim geçmişi (🔔) — ayar kapalı olsa da tutulur
        srv = getattr(self, "_remote", None)
        if srv is not None and self.ctx.settings.remote_notify:
            srv.push_event(title, text, "error" if error else "info")  # 📱 telefona da
        if not self.ctx.settings.notifications:
            return
        if self.isActiveWindow() and not error:
            return  # pencere öndeyken bilgi bildirimi gereksiz
        tray = getattr(self, "tray", None)
        if tray is not None:
            icon = QSystemTrayIcon.MessageIcon.Warning if error else QSystemTrayIcon.MessageIcon.Information
            tray.showMessage(title, text, icon, 6000)
        elif sys.platform.startswith("linux") and shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "Custom Launcher", title, text],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform == "darwin":
            from ..core.runner import _applescript_str

            script = f"display notification {_applescript_str(text)} with title {_applescript_str(title)}"
            subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ================================================================== #
    # Zamanlanmış başlatma / durdurma (#27)
    # ================================================================== #
    def _schedule_tick(self) -> None:
        now = datetime.now()
        minute = now.strftime("%Y-%m-%d %H:%M")
        if minute == self._last_schedule_minute:
            return
        self._last_schedule_minute = minute
        if hasattr(self, "_run_global_rules"):
            self._run_global_rules(now)
        for item_id, action in saves.due_actions(self.ctx.items, now):
            item = self.ctx.items_by_id[item_id]
            if action == "start" and not self.ctx.runner.is_running(item_id):
                self.log_panel.append(item_id, "info", T.SCHED_STARTING)
                self.notify(T.SCHED_TITLE, T.SCHED_NOTIFY_START.format(n=item.name))
                self.request_start(item_id)
            elif action == "stop" and self.ctx.runner.is_running(item_id):
                self.log_panel.append(item_id, "info", T.SCHED_STOPPING)
                self.notify(T.SCHED_TITLE, T.SCHED_NOTIFY_STOP.format(n=item.name))
                self.ctx.runner.stop(item_id)

    # ================================================================== #
    # Pencereyi öne getir (#32)
    # ================================================================== #
    def focus_item_window(self, item_id: str) -> None:
        pid = self.ctx.runner.pid_of(item_id)
        name = self.ctx.items_by_id[item_id].name if item_id in self.ctx.items_by_id else item_id
        if pid and system.focus_process_window(pid):
            self.statusBar().showMessage(T.FOCUS_DONE.format(n=name), 3000)
        else:
            self.statusBar().showMessage(T.FOCUS_FAILED.format(n=name), 6000)

    # ================================================================== #
    # Oyun kayıtları (#48)
    # ================================================================== #
    def backup_item_saves(self, item_id: str, quiet: bool = False) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None or not item.saves:
            return
        try:
            path = saves.backup_saves(item, self.ctx.resolver, self.ctx.data_dir, self.save_mirror_dir())
        except (LauncherError, OSError) as exc:
            if not quiet:
                show_error(self, item.name, exc if isinstance(exc, LauncherError) else LauncherError(T.BK_FAILED, str(exc)))
            else:
                self.log_panel.append(item_id, "error", str(exc))
            return
        self.log_panel.append(item_id, "info", T.SAVES_BACKED_UP.format(p=path.name))
        if not quiet:
            self.statusBar().showMessage(T.SAVES_BACKED_UP.format(p=path.name), 5000)

    def restore_item_saves(self, item_id: str) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        backups = saves.list_save_backups(item_id, self.ctx.data_dir, self.save_mirror_dir())
        if not backups:
            QMessageBox.information(self, T.SAVES_TITLE, T.SAVES_NONE)
            return
        labels = [f"{b.when.strftime('%d.%m.%Y %H:%M:%S')}  ·  {system.human_size(b.size)}" for b in backups]
        choice, ok = QInputDialog.getItem(self, T.SAVES_TITLE, T.SAVES_PICK.format(n=item.name), labels, 0, False)
        if not ok:
            return
        if self.ctx.runner.is_running(item_id):
            QMessageBox.warning(self, T.SAVES_TITLE, T.SAVES_RUNNING)
            return
        backup = backups[labels.index(choice)].path
        try:
            n = saves.restore_saves(item, self.ctx.resolver, self.ctx.data_dir, backup)
        except (OSError, LauncherError) as exc:
            show_error(self, item.name, exc if isinstance(exc, LauncherError) else LauncherError(T.BK_FAILED, str(exc)))
            return
        self.statusBar().showMessage(T.SAVES_RESTORED.format(n=n), 6000)

    # ================================================================== #
    # Kapaklar (#69)
    # ================================================================== #
    def fetch_cover(self, item_id: str, quiet: bool = False) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        key = self.ctx.settings.steamgriddb_api_key
        if not key:
            if not quiet:
                show_error(self, item.name, LauncherError(T.COVER_KEY_TITLE, T.COVER_KEY_TEXT, T.COVER_KEY_HINT))
            return
        profile = item.profile_for(self.ctx.os_name) or next(iter(item.profiles.values()), None)
        appid = covers.steam_appid_of(profile.target if profile else "")
        self.statusBar().showMessage(T.COVER_FETCHING.format(n=item.name), 3000)
        dest = self.ctx.data_dir / "covers"

        def work() -> None:
            try:
                result = covers.fetch_cover(item.name, key, dest, item.id, appid)
            except LauncherError as err:
                result = err
            except Exception as exc:  # noqa: BLE001
                result = LauncherError(T.BK_FAILED, str(exc))
            self._extra_sig.cover_done.emit(item_id, result)

        threading.Thread(target=work, daemon=True, name=f"cover-{item_id}").start()

    def _on_cover_done(self, item_id: str, result) -> None:
        if isinstance(result, LauncherError):
            self.log_panel.append(item_id, "error", result.full_text())
            if result.code in ("sgdb_auth", "sgdb_key"):
                show_error(self, "SteamGridDB", result)
            return
        from .icons import clear_cache

        clear_cache()
        self._config_write(lambda: self.ctx.config.bulk_update({item_id}, lambda r: r.__setitem__("icon", str(result)), "edit"))
        self.statusBar().showMessage(T.COVER_DONE, 4000)

    # ================================================================== #
    # Windows Hızlı Başlatma (#42) ve disk doluluğu (#46)
    # ================================================================== #
    def disable_fast_startup(self) -> None:
        if self.ctx.os_name != "windows":
            QMessageBox.information(self, T.FS_TITLE, T.FS_LINUX_INFO)
            return
        state = system.fast_startup_enabled()
        if state is False:
            QMessageBox.information(self, T.FS_TITLE, T.FS_ALREADY_OFF)
            return
        if QMessageBox.question(self, T.FS_TITLE, T.FS_CONFIRM) != QMessageBox.StandardButton.Yes:
            return
        self.ctx.runner.run_utility("fast-startup", system.disable_fast_startup_command())

    def _update_disk_label(self) -> None:
        info = system.free_percent(system.system_root())
        if info is None:
            self.disk_label.hide()
            return
        pct, free = info
        warn = self.ctx.settings.disk_warn_percent
        self.disk_label.setText(T.DISK_LABEL.format(p=f"{pct:.0f}", f=system.human_size(free)))
        self.disk_label.setObjectName("DiskBad" if pct < warn / 2 else "DiskWarn" if pct < warn else "DriveOk")
        self.disk_label.setToolTip(T.DISK_TIP.format(r=system.system_root(), p=f"{pct:.1f}", f=system.human_size(free)))
        self.disk_label.style().unpolish(self.disk_label)
        self.disk_label.style().polish(self.disk_label)
        if pct < warn and not getattr(self, "_disk_warned", False):
            self._disk_warned = True
            self.log_panel.append("_sistem", "error", T.DISK_WARN.format(p=f"{pct:.1f}", f=system.human_size(free)))
            self.notify(T.DISK_TITLE, T.DISK_WARN.format(p=f"{pct:.1f}", f=system.human_size(free)), error=True)
