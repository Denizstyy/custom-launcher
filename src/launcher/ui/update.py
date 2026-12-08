"""Arayüz tarafı güncelleme akışı: arka planda kontrol, diyalog, indirme ilerlemesi, yeniden başlatma."""

from __future__ import annotations

import html
import logging
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox, QProgressDialog, QToolButton, QWidget

from .. import __version__
from .. import strings as T
from ..core import updater
from ..core.errors import LauncherError
from .dialogs import show_error

log = logging.getLogger("launcher.update")


class _Signals(QObject):
    checked = Signal(object, bool)      # ReleaseInfo | LauncherError, kullanıcı mı istedi
    progress = Signal(int, int)
    applied = Signal(object)            # str (özet) | Path (yeni exe) | LauncherError


class UpdateController(QObject):
    """Üst çubuktaki güncelleme butonunu ve tüm güncelleme diyaloglarını yönetir."""

    RECHECK_MS = 6 * 3600 * 1000        # açık kaldıkça 6 saatte bir denetle
    IDLE_RESTART_MS = 60 * 1000         # kurulmuş güncelleme için uygun anı dakikada bir kolla

    def __init__(self, window: QWidget, button: QToolButton, app_dir: Path, data_dir: Path, auto_check: bool,
                 auto_install: bool = True):
        super().__init__(window)
        self.auto_install = auto_install
        self._silent = False                    # otomatik (sorusuz) kurulum sürüyor
        self.pending: str | None = None         # kurulmuş, yeniden başlatma bekleyen sürüm
        self._failed: set[str] = set()          # otomatik kurulumu başarısız olan sürümler (tekrar denenmez)
        self._applying = ""
        self.window = window
        self.button = button
        self.app_dir = app_dir
        self.cache = data_dir / "update_check.json"
        self.mode = updater.install_mode(app_dir)
        self.latest: updater.ReleaseInfo | None = None
        self._busy = False
        self._progress: QProgressDialog | None = None
        self.sig = _Signals()
        self.sig.checked.connect(self._on_checked)
        self.sig.progress.connect(self._on_progress)
        self.sig.applied.connect(self._on_applied)
        self.button.clicked.connect(self._on_button)
        self._set_button()
        updater.cleanup_old_exe()
        self._recheck = QTimer(self)
        self._recheck.timeout.connect(lambda: self.check(user=False))
        self._idle = QTimer(self)
        self._idle.timeout.connect(self._restart_if_idle)
        if auto_check:
            self.check(user=False)
            self._recheck.start(self.RECHECK_MS)

    # ------------------------------------------------------------------ #
    def _set_button(self) -> None:
        if self.pending:
            self.button.setText(T.UPD_READY.format(v=self.pending))
            self.button.setObjectName("UpdateAvailable")
            self.button.setToolTip(T.UPD_READY_TIP.format(v=self.pending))
        elif self.latest and updater.is_newer(self.latest.version):
            self.button.setText(T.UPD_BTN_AVAILABLE.format(v=self.latest.version))
            self.button.setObjectName("UpdateAvailable")
            self.button.setToolTip(T.UPD_TIP_AVAILABLE.format(v=self.latest.version, c=__version__))
        else:
            self.button.setText(f"v{__version__}")
            self.button.setObjectName("")
            self.button.setToolTip(T.UPD_TIP_CHECK)
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)

    def _on_button(self) -> None:
        if self.pending:
            restart_app(self.window)
        elif self.latest and updater.is_newer(self.latest.version):
            self._offer(self.latest)
        else:
            self.check(user=True)

    def check(self, user: bool) -> None:
        if self._busy or (self.pending and not user):
            return
        self._busy = True
        if user:
            self.button.setText(T.UPD_CHECKING)

        def work() -> None:
            try:
                info = updater.cached_check(self.cache, force=user)
                self.sig.checked.emit(info, user)
            except LauncherError as err:
                self.sig.checked.emit(err, user)
            except Exception as exc:  # noqa: BLE001
                self.sig.checked.emit(LauncherError(str(exc)), user)

        threading.Thread(target=work, daemon=True, name="update-check").start()

    def _on_checked(self, result, user: bool) -> None:
        self._busy = False
        if isinstance(result, LauncherError):
            log.info("Güncelleme kontrolü başarısız: %s", result)
            self._set_button()
            if user:
                show_error(self.window, T.UPD_TITLE, result)
            return
        self.latest = result
        self._set_button()
        if updater.is_newer(result.version):
            log.info("Yeni sürüm var: %s (mevcut %s)", result.version, __version__)
            if user:
                self._offer(result)
            elif self.can_auto_install and result.version not in self._failed and result.version != self.pending:
                self._apply(result, silent=True)  # sormadan arka planda indir ve kur
            elif hasattr(self.window, "notify"):
                self.window.notify(T.UPD_TITLE, T.UPD_TIP_AVAILABLE.format(v=result.version, c=__version__))
        elif user:
            QMessageBox.information(self.window, T.UPD_TITLE, T.UPD_UP_TO_DATE.format(v=__version__))

    # ------------------------------------------------------------------ #
    def _offer(self, info: updater.ReleaseInfo) -> None:
        box = QMessageBox(self.window)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(T.UPD_TITLE)
        box.setText(T.UPD_AVAILABLE_TEXT.format(v=html.escape(info.version), c=__version__))
        notes = info.notes or "—"
        box.setInformativeText({"git": T.UPD_MODE_GIT, "exe": T.UPD_MODE_EXE, "manual": T.UPD_MODE_MANUAL}[self.mode])
        box.setDetailedText(notes)
        update_btn = None
        if self.mode in ("git", "exe"):
            update_btn = box.addButton(T.UPD_INSTALL, QMessageBox.ButtonRole.AcceptRole)
        page_btn = box.addButton(T.UPD_OPEN_PAGE, QMessageBox.ButtonRole.ActionRole)
        box.addButton(T.UPD_LATER, QMessageBox.ButtonRole.RejectRole)
        if update_btn:
            box.setDefaultButton(update_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is page_btn:
            QDesktopServices.openUrl(QUrl(info.url))
        elif update_btn is not None and clicked is update_btn:
            self._apply(info)

    @property
    def can_auto_install(self) -> bool:
        return self.auto_install and self.mode in ("git", "exe")

    def _apply(self, info: updater.ReleaseInfo, silent: bool = False) -> None:
        self._busy = True
        self._silent = silent
        self._applying = info.version
        if silent:
            self.button.setText(T.UPD_AUTO_DOWNLOADING.format(v=info.version))
        elif self.mode == "exe":
            self._progress = QProgressDialog(T.UPD_DOWNLOADING.format(v=info.version), None, 0, 100, self.window)
            self._progress.setWindowTitle(T.UPD_TITLE)
            self._progress.setWindowModality(Qt.WindowModality.WindowModal)
            self._progress.setMinimumDuration(0)
            self._progress.setValue(0)
        else:
            self.button.setText(T.UPD_APPLYING)

        def work() -> None:
            try:
                if self.mode == "exe":
                    result = updater.update_exe(info, lambda d, t: self.sig.progress.emit(d, t))
                else:
                    result = updater.update_git(self.app_dir, info.tag)
                self.sig.applied.emit(result)
            except LauncherError as err:
                self.sig.applied.emit(err)
            except Exception as exc:  # noqa: BLE001
                self.sig.applied.emit(LauncherError(str(exc)))

        threading.Thread(target=work, daemon=True, name="update-apply").start()

    def _on_progress(self, done: int, total: int) -> None:
        if self._progress and total:
            self._progress.setValue(int(done * 100 / total))
        elif self._silent and total:
            self.button.setText(T.UPD_AUTO_PERCENT.format(p=int(done * 100 / total)))

    def _on_applied(self, result) -> None:
        self._busy = False
        if self._progress:
            self._progress.close()
            self._progress = None
        if isinstance(result, LauncherError):
            self._set_button()
            if self._silent:
                # Sessiz kurulum olmadı: bir daha zorlamadan kullanıcıya bırak (düğme "⬆ Güncelle" kalır)
                log.warning("Otomatik güncelleme başarısız: %s", result)
                self._failed.add(self._applying)
                if hasattr(self.window, "notify"):
                    self.window.notify(T.UPD_TITLE, T.UPD_AUTO_FAILED.format(e=result.title), error=True)
            else:
                show_error(self.window, T.UPD_TITLE, result)
            return
        log.info("Güncelleme uygulandı: %s", result)
        if self._silent:
            self.pending = self._applying
            self._set_button()
            if hasattr(self.window, "_log_system"):
                self.window._log_system(T.UPD_AUTO_DONE.format(v=self.pending))
            if hasattr(self.window, "notify"):
                self.window.notify(T.UPD_TITLE, T.UPD_AUTO_DONE.format(v=self.pending))
            self._idle.start(self.IDLE_RESTART_MS)
            self._restart_if_idle()
            return
        answer = QMessageBox.question(
            self.window, T.UPD_TITLE, T.UPD_DONE_RESTART,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
        if answer == QMessageBox.StandardButton.Yes:
            restart_app(self.window)
        else:
            self.button.setText(T.UPD_PENDING_RESTART)


    def _restart_if_idle(self) -> None:
        """Kurulmuş güncelleme: launcher tepside bekliyor ve hiçbir şey çalışmıyorsa sessizce yeni sürüme geç."""
        if not self.pending:
            return
        runner = getattr(getattr(self.window, "ctx", None), "runner", None)
        if self.window.isVisible() or (runner is not None and runner.running_ids()):
            return  # kullanıcı kullanıyor: bir sonraki açılışta ya da düğmeyle
        log.info("Boşta: v%s için sessizce yeniden başlatılıyor", self.pending)
        self._idle.stop()
        restart_app(self.window, minimized=True)


def restart_app(window: QWidget, minimized: bool = False) -> bool:
    """Pencereyi kapatıp (çalışan uygulama onayı dahil) launcher'ı yeniden başlatır."""
    window._quitting = True  # tepsiye küçültme yerine gerçekten kapat
    if not window.close():
        window._quitting = False
        return False
    args = [a for a in sys.argv[1:] if not a.startswith("--lang")]
    if minimized and "--minimized" not in args:
        args.append("--minimized")
    if getattr(sys, "frozen", False):
        QProcess.startDetached(str(updater.self_binary()), args)
    else:
        QProcess.startDetached(sys.executable, [sys.argv[0], *args])
    QApplication.quit()
    return True
