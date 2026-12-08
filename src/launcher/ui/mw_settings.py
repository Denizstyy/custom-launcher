"""Yedekler, dışa/içe aktarma, görünüm menüsü, ayarlar penceresi, sihirbaz, dil.

MainWindow'a karıştırılır (mixin); self, MainWindow örneğidir.
"""

from __future__ import annotations
import time
import os
from pathlib import Path
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QMessageBox,
)
from .. import strings as T
from ..i18n import get_language, set_language
from ..core.errors import LauncherError
from ..core.platform import open_in_editor
from .dialogs import show_error
from .wizard import SetupWizard
from ..core import backup, system
from .backup_dialog import BackupDialog
from .settings_dialog import SettingsDialog
from .stats import StatsDialog
from .theme import apply_theme
from .update import restart_app


class SettingsMixin:
    def show_backups(self) -> None:
        dlg = BackupDialog(self, self.ctx.root)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected:
            self._config_write(lambda: backup.restore(self.ctx.root, dlg.selected))
            self.statusBar().showMessage(T.BK_RESTORED, 5000)

    def export_config(self) -> None:
        default = str(Path.home() / f"custom-launcher-{time.strftime('%Y%m%d')}.zip")
        path, _f = QFileDialog.getSaveFileName(self, T.BK_EXPORT, default, "Zip (*.zip)")
        if not path:
            return
        try:
            n = backup.export_zip(self.ctx.root, Path(path))
        except OSError as exc:
            show_error(self, T.BK_EXPORT, LauncherError(T.BK_FAILED, str(exc)))
            return
        self.statusBar().showMessage(T.BK_EXPORTED.format(n=n, p=path), 6000)

    def import_config(self) -> None:
        path, _f = QFileDialog.getOpenFileName(self, T.BK_IMPORT, str(Path.home()), "Zip (*.zip)")
        if not path:
            return
        answer = QMessageBox.question(self, T.BK_IMPORT, T.BK_IMPORT_CONFIRM)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self._config_write(lambda: backup.import_zip(self.ctx.root, Path(path))):
            self.statusBar().showMessage(T.BK_IMPORTED, 5000)

    def move_config_location(self) -> None:
        from .. import paths

        if self.ctx.root == paths.APP_DIR or os.environ.get("CUSTOM_LAUNCHER_HOME"):
            QMessageBox.information(self, T.BK_MOVE, T.BK_MOVE_PORTABLE.format(p=self.ctx.root))
            return
        folder = QFileDialog.getExistingDirectory(self, T.BK_MOVE, str(self.ctx.root))
        if not folder:
            return
        target = Path(folder)
        if target.name != "CustomLauncher":
            target = target / "CustomLauncher"
        answer = QMessageBox.question(self, T.BK_MOVE, T.BK_MOVE_CONFIRM.format(p=target))
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            backup.move_config(self.ctx.root, target, paths.location_pointer())
        except (OSError, LauncherError) as exc:
            show_error(self, T.BK_MOVE, exc if isinstance(exc, LauncherError) else LauncherError(T.BK_FAILED, str(exc)))
            return
        QMessageBox.information(self, T.BK_MOVE, T.BK_MOVED.format(p=target))
        restart_app(self)

    def _fill_view_menu(self) -> None:
        m = self.view_menu
        m.clear()
        st = self.ctx.settings

        def section(title: str, key: str, current: str, options: list[tuple[str, str]]) -> None:
            m.addSection(title)
            group = QActionGroup(m)
            for value, label in options:
                act = m.addAction(label)
                act.setCheckable(True)
                act.setChecked(value == current)
                group.addAction(act)
                act.triggered.connect(lambda _c=False, k=key, v=value: self._set_view_setting(k, v))

        section(T.VIEW_LAYOUT, "view", st.view, [("grid", T.VIEW_GRID), ("compact", T.VIEW_COMPACT), ("list", T.VIEW_LIST)])
        section(T.VIEW_SORT, "sort", st.sort, [("favorites", T.SORT_FAVORITES), ("name", T.SORT_NAME),
                                               ("usage", T.SORT_USAGE), ("playtime", T.SORT_PLAYTIME),
                                               ("recent", T.SORT_RECENT), ("forgotten", T.SORT_FORGOTTEN),
                                               ("manual", T.SORT_MANUAL)])
        section(T.VIEW_THEME, "theme", st.theme, [("dark", T.THEME_DARK), ("light", T.THEME_LIGHT), ("auto", T.THEME_AUTO)])
        section(T.VIEW_CARD_SIZE, "card_scale", st.card_scale, [(0.85, T.SIZE_SMALL), (1.0, T.SIZE_NORMAL), (1.2, T.SIZE_LARGE)])
        section(T.VIEW_ACCENT, "accent", st.accent, [(k, getattr(T, f"ACCENT_{k.upper()}")) for k in
                                                     ("purple", "blue", "green", "orange", "pink", "red", "teal")])
        m.addSeparator()
        anim = m.addAction(T.VIEW_ANIMATIONS)
        anim.setCheckable(True)
        anim.setChecked(st.animations)
        anim.toggled.connect(lambda on: self._set_view_setting("animations", on))

    def _set_view_setting(self, key: str, value: str) -> None:
        try:
            self.ctx.config.set_setting(key, value)
        except LauncherError as err:
            show_error(self, "settings.json", err)
            return
        setattr(self.ctx.settings, key, value)
        self._config_hash = self._hash_config()  # kendi yazdığımız değişiklik için tam yeniden yükleme gerekmez
        if key in ("theme", "accent"):
            apply_theme(QApplication.instance(), self.ctx.app_dir, self.ctx.settings.theme, self.ctx.settings.accent,
                        self.ctx.settings.font_scale)
            for card in self.cards.values():
                card.set_item(card.item)
            self.log_panel._rerender()
        if key == "sort" and value == "manual":
            self.statusBar().showMessage(T.SORT_MANUAL_HINT, 6000)
        self._apply_filters()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_relayout_timer"):
            self._relayout_timer.start()

    _EXAMPLE_IDS = {"windows-oyunu", "windows-game", "http-sunucu", "http-server", "localhost-8000",
                    "sistem-raporu", "system-report", "kucuk-resim-onbellegi", "thumbnail-cache"}

    def open_settings_dialog(self) -> None:
        dlg = SettingsDialog(self, self.ctx.config.raw_settings(), self.ctx.os_name)
        if dlg.exec() != QDialog.DialogCode.Accepted or dlg.result is None:
            return
        try:
            if dlg.autostart_wanted != system.autostart_enabled():
                system.set_autostart(dlg.autostart_wanted)
        except OSError as exc:
            show_error(self, T.SET_AUTOSTART, LauncherError(T.BK_FAILED, str(exc)))
        self._apply_settings(dlg.result, dlg.language_changed)

    def _apply_settings(self, data: dict, language_changed: bool) -> None:
        try:
            self.ctx.config.write_settings(data)
        except LauncherError as err:
            show_error(self, "settings.json", err)
            return
        if language_changed:
            self.statusBar().showMessage(T.LANG_RESTART, 3000)
            restart_app(self)
            return
        self.reload_config()
        apply_theme(QApplication.instance(), self.ctx.app_dir, self.ctx.settings.theme, self.ctx.settings.accent, self.ctx.settings.font_scale)
        self.log_panel._rerender()
        self._apply_v18_settings()
        self.statusBar().showMessage(T.SET_SAVED, 4000)

    def open_setup_wizard(self) -> None:
        wiz = SetupWizard(self, self.ctx.config.raw_settings(), self.ctx.os_name,
                          lambda: self.scan_items("programs"), lambda: self.scan_items("games"),
                          lambda: self.scan_items("all"))
        accepted = wiz.exec() == QDialog.DialogCode.Accepted
        raw = self.ctx.config.raw_settings()
        if not accepted:
            raw["setup_done"] = True  # iptal edilse de bir daha otomatik açılmasın (⚙ menüsünden açılabilir)
            try:
                self.ctx.config.write_settings(raw)
            except LauncherError:
                pass
            return
        raw.update(wiz.settings_patch)
        if wiz.remove_examples:
            ids = {i.id for i in self.ctx.items if i.id in self._EXAMPLE_IDS}
            if ids:
                self._config_write(lambda: self.ctx.config.delete_items(ids))
            for g in list(self.ctx.groups):
                if g.id in ("gelistirme-modu", "dev-mode"):
                    self._config_write(lambda gid=g.id: self.ctx.config.delete_group(gid))
        self._apply_settings(raw, wiz.settings_patch.get("language") != self.ctx.config.raw_settings().get("language"))

    def show_help(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(T.HELP_TITLE)
        box.setText(T.HELP_TEXT)
        box.exec()

    def show_stats(self) -> None:
        StatsDialog(self, self.ctx.history, {i.id: i.name for i in self.ctx.items}).exec()

    def _change_language(self, code: str) -> None:
        if code == get_language():
            return
        try:
            self.ctx.config.set_setting("language", code)
        except LauncherError as err:
            show_error(self, "settings.json", err)
            return
        self._config_hash = self._hash_config()
        set_language(code)  # yeniden başlatma onayı penceresi de yeni dilde çıksın
        self.statusBar().showMessage(T.LANG_RESTART, 3000)
        restart_app(self)  # çalışan uygulama varsa kullanıcı iptal edebilir

    def _open_config(self, item_id: str | None) -> None:
        line = self.ctx.config.find_item_line(item_id) if item_id else 1
        try:
            how = open_in_editor(self.ctx.config.apps_path, line, self.ctx.settings.editor, self.ctx.os_name)
            self._log_system(T.MSG_CONFIG_OPENED.format(h=how, l=line))
        except OSError as exc:
            show_error(self, "apps.json", LauncherError(T.DLG_EDITOR_FAIL, str(exc), T.DLG_EDITOR_HINT))

    def _open_settings(self) -> None:
        try:
            open_in_editor(self.ctx.config.settings_path, 1, self.ctx.settings.editor, self.ctx.os_name)
        except OSError as exc:
            show_error(self, "settings.json", LauncherError(T.DLG_EDITOR_FAIL, str(exc)))
