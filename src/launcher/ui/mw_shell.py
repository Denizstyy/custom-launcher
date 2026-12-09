"""Sistem tepsisi, hızlı başlatıcı, tek örnek mesajları, açılış animasyonu, OS'e geçiş.

MainWindow'a karıştırılır (mixin); self, MainWindow örneğidir.
"""

from __future__ import annotations
import threading

from PySide6.QtCore import QEasingCurve, QObject, QPropertyAnimation, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
)
from .. import strings as T
from ..core.errors import LauncherError
from ..core.models import OS_LABELS
from .dialogs import show_error
from ..core import dualboot
from ..core.bootswitch import (
    find_windows_entry,
    linux_reboot_command,
    windows_reboot_command,
    windows_reboot_script,
)


class _DualBootSignals(QObject):
    detected = Signal(object)   # DualBootInfo


class ShellMixin:
    # ------------------------------------------------------------------ #
    # Dual-boot algılama: ⏻ düğmesi yalnızca ikinci OS varsa gösterilir
    # ------------------------------------------------------------------ #
    def _setup_dualboot(self) -> None:
        self._dualboot_info = None
        self._dualboot_sig = _DualBootSignals(self)
        self._dualboot_sig.detected.connect(self._on_dualboot_detected)
        self._apply_dualboot()
        os_name = self.ctx.os_name
        threading.Thread(target=lambda: self._dualboot_sig.detected.emit(dualboot.detect(os_name)),
                         daemon=True, name="dualboot-detect").start()

    def _on_dualboot_detected(self, info) -> None:
        self._dualboot_info = info
        if info.detected:
            self._log_system(T.DUALBOOT_FOUND.format(r=info.reason))
        elif info.detected is False and self.ctx.settings.dual_boot == "auto":
            self._log_system(T.DUALBOOT_NONE)
        self._apply_dualboot()

    def _apply_dualboot(self) -> None:
        mode = self.ctx.settings.dual_boot
        if mode == "auto" and self._dualboot_info is None:
            visible = False  # algılama bitene kadar gizli (kısa süre)
        else:
            visible = dualboot.resolve(mode, self._dualboot_info, self.ctx.os_name)
        self.power_btn.setVisible(visible)

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon() if not self.windowIcon().isNull()
                                    else QIcon(str(self.ctx.app_dir / "assets" / "icons" / "app.svg")), self)
        self.tray.setToolTip(T.WINDOW_TITLE)
        self.tray_menu = QMenu()
        self.tray_menu.aboutToShow.connect(self._fill_tray_menu)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _fill_tray_menu(self) -> None:
        m = self.tray_menu
        m.clear()
        m.addAction(T.TRAY_SHOW, self.show_from_tray)
        m.addAction(T.TRAY_QUICK, self.open_quick)
        m.addAction(T.BIG_OPEN, self.open_bigscreen)
        favs = [i for i in self.ctx.items if i.favorite and i.profile_for(self.ctx.os_name)]
        if favs:
            sub = m.addMenu(T.FAVORITES_ONLY)
            for it in favs[:15]:
                sub.addAction(it.name, lambda _=False, i=it.id: self.request_start(i))
        if self.ctx.groups:
            sub = m.addMenu(T.GRP_BAND.rstrip(":"))
            for g in self.ctx.groups:
                sub.addAction(g.name, lambda _=False, gid=g.id: self.launch_group(gid))
        running = self.ctx.runner.running_ids()
        if running:
            sub = m.addMenu(T.TRAY_RUNNING.format(n=len(running)))
            for rid in running:
                name = self.ctx.items_by_id[rid].name if rid in self.ctx.items_by_id else rid
                sub.addAction(f"■ {name}", lambda _=False, i=rid: self.request_stop(i))
        plugins = self.plugin_menu(m)
        if plugins is not None:
            m.addMenu(plugins)
        m.addSeparator()
        m.addAction(T.TRAY_QUIT, self.quit_app)

    def _on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.show_from_tray()

    def show_animated(self) -> None:
        if not self.ctx.settings.animations:
            self.show()
            return
        # Pencere saydamlığı Wayland/offscreen'de desteklenmiyor (her karede uyarı basar); orada yalnızca kartlar canlanır.
        platform = QApplication.platformName().lower()
        if platform.startswith(("wayland", "offscreen", "minimal")):
            self.show()
        else:
            self.setWindowOpacity(0.0)
            self.show()
            fade = QPropertyAnimation(self, b"windowOpacity", self)
            fade.setDuration(320)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.setEasingCurve(QEasingCurve.Type.OutCubic)
            fade.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        QTimer.singleShot(60, self._cascade_cards)

    def _cascade_cards(self) -> None:
        """Görünen ilk kartlar 35 ms arayla, soldan sağa / yukarıdan aşağı belirir."""
        visible = [self.flow.itemAt(i).widget() for i in range(self.flow.count())]
        visible = [c for c in visible if c is not None and c.isVisible()][:30]
        widgets = [self.group_band, self.recent_band, *visible]
        for idx, widget in enumerate(widgets):
            if not widget.isVisible():
                continue
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(0.0)
            widget.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b"opacity", widget)
            anim.setDuration(380)
            anim.setStartValue(0.0)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            # Bittiğinde efekti kaldır: kalıcı efektler çizimi yavaşlatır ve metni bulanıklaştırabilir
            anim.finished.connect(lambda w=widget: w.setGraphicsEffect(None))
            QTimer.singleShot(idx * 35, lambda a=anim: a.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped))

    def show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def open_quick(self) -> None:
        usage = {i.id: self.ctx.history.get(i.id).count for i in self.ctx.items}
        self.quick.open(self.ctx.items, self.ctx.groups, usage, self.ctx.os_name, self._resolve_target,
                        commands=self.palette_commands() if hasattr(self, "palette_commands") else None)

    def handle_instance_message(self, message: str) -> None:
        """İkinci kez çalıştırılan launcher'dan gelen istek (show / quick)."""
        if message == "quick":
            self.open_quick()
        elif message == "bigscreen":
            self.open_bigscreen()
        elif message == "overlay" and hasattr(self, "toggle_overlay"):
            self.toggle_overlay()
        elif message == "clip" and hasattr(self, "save_clip"):
            self.save_clip()
        else:
            self.show_from_tray()

    def quit_app(self) -> None:
        self._quitting = True
        if self.close():
            self._shutdown_v18()
            self._shutdown_remote()
            self._shutdown_play()
            self._shutdown_more()
            QApplication.quit()
        else:
            self._quitting = False

    def reboot_to_other_os(self) -> None:
        if self.ctx.os_name == "macos":
            return  # düğme macOS'te gizli; kısayolla tetiklenirse hiçbir şey yapma
        other = "windows" if self.ctx.os_name == "linux" else "linux"
        try:
            if self.ctx.os_name == "linux":
                entry = find_windows_entry(self.ctx.settings.reboot_target)
                detail = T.BOOT_ENTRY.format(e=f"Boot{entry.entry_id} — {entry.label}")
            else:
                entry = None
                detail = T.BOOT_ENTRY.format(e=self.ctx.settings.reboot_target or T.BOOT_AUTO)
        except LauncherError as err:
            show_error(self, T.BOOT_TITLE, err)
            return
        running = self.ctx.runner.running_ids()
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(T.BOOT_TITLE)
        box.setText(T.BOOT_CONFIRM.format(o=OS_LABELS[other]))
        info = detail + "\n\n" + T.BOOT_INFO
        if running:
            info += "\n\n" + T.BOOT_RUNNING.format(n=len(running))
        box.setInformativeText(info)
        yes = box.addButton(T.BOOT_YES.format(o=OS_LABELS[other]), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton(T.DLG_CANCEL, QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is not yes:
            return
        self._log_system(T.BOOT_STARTING.format(o=OS_LABELS[other]))
        if self.ctx.os_name == "linux":
            self.ctx.runner.run_utility("reboot", linux_reboot_command(entry))
        else:
            script, err_file = windows_reboot_script(self.ctx.settings.reboot_target)
            self._reboot_err_file = err_file
            self.ctx.runner.run_utility("reboot", windows_reboot_command(script))
