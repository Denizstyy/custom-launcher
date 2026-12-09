"""Ayarlar penceresi (#81) ve sürücü algılama (#82).

settings.json'u elle düzenlemeye gerek bırakmaz; '_' ile başlayan yorumlar ve
bilinmeyen alanlar korunur.
"""

from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import strings as T
from ..core.system import detect_drives, merge_detected
from ..core.models import DriveSpec
from ..core.vr import RUNTIME_NAMES

_DRIVE_COLS = ("alias", "label", "linux", "windows", "macos", "device", "uuid")


class DrivesTable(QWidget):
    """Sürücü takma adları tablosu + 'Sürücüleri algıla'."""

    def __init__(self, drives: dict[str, Any], os_name: str):
        super().__init__()
        self.os_name = os_name
        lay = QVBoxLayout(self)
        info = QLabel(T.SET_DRIVES_INFO)
        info.setWordWrap(True)
        info.setObjectName("WizardText")
        lay.addWidget(info)
        self.table = QTableWidget(0, len(_DRIVE_COLS))
        self.table.setHorizontalHeaderLabels([T.SET_DRV_ALIAS, T.SET_DRV_LABEL, "Linux", "Windows", "macOS",
                                              T.SET_DRV_DEVICE, "UUID"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        for col, width in enumerate((90, 130, 230, 80, 160, 200)):
            self.table.setColumnWidth(col, width)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        detect = QPushButton(T.SET_DRV_DETECT)
        detect.setObjectName("Primary")
        detect.clicked.connect(self.detect)
        add = QPushButton(T.SET_DRV_ADD)
        add.clicked.connect(lambda: self._add_row("", {}))
        remove = QPushButton(T.SET_DRV_REMOVE)
        remove.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()) if self.table.currentRow() >= 0 else None)
        row.addWidget(detect)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        lay.addLayout(row)
        self._extra: dict[str, dict] = {}  # tabloda olmayan alanlar ('_not' gibi) korunur
        for alias, spec in drives.items():
            if alias.startswith("_") or not isinstance(spec, dict):
                continue
            self._add_row(alias, spec)

    def _add_row(self, alias: str, spec: dict[str, Any]) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        values = [alias, spec.get("label", ""), spec.get("linux") or "", spec.get("windows") or "",
                  spec.get("macos") or "", spec.get("device") or "", spec.get("uuid") or ""]
        for c, v in enumerate(values):
            self.table.setItem(r, c, QTableWidgetItem(str(v)))
        self._extra[alias] = {k: v for k, v in spec.items() if k not in _DRIVE_COLS}

    def drives(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for r in range(self.table.rowCount()):
            cells = [(self.table.item(r, c).text().strip() if self.table.item(r, c) else "") for c in range(len(_DRIVE_COLS))]
            alias = cells[0]
            if not alias:
                continue
            spec = dict(self._extra.get(alias, {}))
            for key, value in zip(_DRIVE_COLS[1:], cells[1:]):
                if value:
                    spec[key] = value
                elif key in ("linux", "windows", "macos", "device", "uuid"):
                    spec[key] = None
            out[alias] = spec
        return out

    def detect(self) -> None:
        current = self.drives()
        existing = {k: DriveSpec(k) for k in current}
        merged = merge_detected(current, detect_drives(existing), self.os_name)
        self.table.setRowCount(0)
        self._extra.clear()
        for alias, spec in merged.items():
            self._add_row(alias, spec)


class SettingsDialog(QDialog):
    """Sonuç: self.result (yazılacak ayar sözlüğü), self.language_changed."""

    def __init__(self, parent: QWidget, raw: dict[str, Any], os_name: str):
        super().__init__(parent)
        self.setWindowTitle(T.SET_TITLE)
        self.resize(860, 600)
        self.raw = copy.deepcopy(raw)
        self.result: dict[str, Any] | None = None
        self.language_changed = False
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs, 1)

        def combo(options: list[tuple[str, str]], value: str) -> QComboBox:
            c = QComboBox()
            for v, label in options:
                c.addItem(label, v)
            c.setCurrentIndex(max(c.findData(value), 0))
            return c

        def check(text: str, value: bool) -> QCheckBox:
            c = QCheckBox(text)
            c.setChecked(bool(value))
            return c

        # --- Genel ---
        general = QWidget()
        f = QFormLayout(general)
        self.language = combo([("auto", T.SET_LANG_AUTO), ("tr", "Türkçe"), ("en", "English")], raw.get("language", "auto"))
        self.theme = combo([("dark", T.THEME_DARK), ("light", T.THEME_LIGHT), ("auto", T.THEME_AUTO)], raw.get("theme", "dark"))
        self.view = combo([("grid", T.VIEW_GRID), ("compact", T.VIEW_COMPACT), ("list", T.VIEW_LIST)], raw.get("view", "grid"))
        self.sort = combo([("favorites", T.SORT_FAVORITES), ("name", T.SORT_NAME), ("usage", T.SORT_USAGE),
                           ("playtime", T.SORT_PLAYTIME), ("recent", T.SORT_RECENT), ("forgotten", T.SORT_FORGOTTEN),
                           ("manual", T.SORT_MANUAL)], raw.get("sort", "favorites"))
        f.addRow(T.SET_LANGUAGE, self.language)
        f.addRow(T.VIEW_THEME, self.theme)
        f.addRow(T.VIEW_LAYOUT, self.view)
        f.addRow(T.VIEW_SORT, self.sort)
        self.accent = combo([(k, getattr(T, f"ACCENT_{k.upper()}")) for k in
                             ("purple", "blue", "green", "orange", "pink", "red", "teal")], raw.get("accent", "purple"))
        self.font_scale = combo([("0.9", T.SIZE_SMALL), ("1.0", T.SIZE_NORMAL), ("1.15", T.SIZE_LARGE), ("1.3", T.SIZE_XLARGE)],
                                f"{float(raw.get('font_scale', 1.0)):g}" if f"{float(raw.get('font_scale', 1.0)):g}" in ("0.9", "1.15", "1.3") else "1.0")
        self.card_scale = combo([("0.85", T.SIZE_SMALL), ("1.0", T.SIZE_NORMAL), ("1.2", T.SIZE_LARGE)],
                                f"{float(raw.get('card_scale', 1.0)):g}" if f"{float(raw.get('card_scale', 1.0)):g}" in ("0.85", "1.2") else "1.0")
        f.addRow(T.VIEW_ACCENT, self.accent)
        f.addRow(T.SET_FONT_SIZE, self.font_scale)
        f.addRow(T.VIEW_CARD_SIZE, self.card_scale)
        self.background = combo([("none", T.BG_NONE), ("cover", T.BG_COVER)], raw.get("background", "none"))
        self.background.setToolTip(T.BG_TIP)
        f.addRow(T.BG_LABEL, self.background)
        self.hotkey = QLineEdit(raw.get("quick_hotkey", "ctrl+alt+space"))
        self.hotkey.setPlaceholderText("ctrl+alt+space")
        self.hotkey.setToolTip(T.HK_TIP)
        if os_name == "windows":
            f.addRow(T.HK_LABEL, self.hotkey)
        self.overlay_hotkey = QLineEdit(raw.get("overlay_hotkey", "ctrl+alt+o"))
        self.clip_hotkey = QLineEdit(raw.get("clip_hotkey", "ctrl+alt+r"))
        for w in (self.overlay_hotkey, self.clip_hotkey):
            w.setToolTip(T.HK_TIP)
        if os_name == "windows":
            f.addRow(T.OV_HOTKEY, self.overlay_hotkey)
            f.addRow(T.CL_HOTKEY, self.clip_hotkey)
        self.home_dashboard = QCheckBox(T.DB_OPT)
        self.home_dashboard.setChecked(bool(raw.get("home_dashboard", True)))
        f.addRow("", self.home_dashboard)
        self.animations = check(T.SET_ANIMATIONS, raw.get("animations", True))
        self.tray = check(T.SET_TRAY, raw.get("minimize_to_tray", True))
        self.notifications = check(T.SET_NOTIFICATIONS, raw.get("notifications", True))
        self.updates = check(T.SET_UPDATES, raw.get("check_updates", True))
        self.auto_update = check(T.SET_AUTO_UPDATE, raw.get("auto_update", True))
        self.auto_update.setToolTip(T.SET_AUTO_UPDATE_TIP)
        self.updates.toggled.connect(self.auto_update.setEnabled)
        self.auto_update.setEnabled(self.updates.isChecked())
        self.hide_unsupported = check(T.SET_HIDE_UNSUPPORTED, raw.get("hide_unsupported", True))
        from ..core.system import autostart_enabled

        self.autostart = check(T.SET_AUTOSTART, autostart_enabled())
        self.detect_external = check(T.SET_DETECT_EXTERNAL, raw.get("detect_external", True))
        self.protondb = check(T.SET_PROTONDB, raw.get("protondb", True))
        self.gamepad = check(T.SET_GAMEPAD, raw.get("gamepad", True))
        for w in (self.animations, self.tray, self.notifications, self.updates, self.auto_update, self.hide_unsupported,
                  self.autostart, self.detect_external, self.protondb, self.gamepad):
            f.addRow("", w)
        tabs.addTab(general, T.ED_TAB_GENERAL)

        # --- Başlatma ---
        launch = QWidget()
        f2 = QFormLayout(launch)
        self.confirm = check(T.SET_CONFIRM_DANGEROUS, raw.get("confirm_dangerous", True))
        self.dry_run = check(T.SET_DRY_RUN, raw.get("dry_run", False))
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(1, 3600)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(float(raw.get("command_timeout", 60)))
        self.grace = QDoubleSpinBox()
        self.grace.setRange(0, 120)
        self.grace.setSuffix(" s")
        self.grace.setValue(float(raw.get("stop_grace_seconds", 5)))
        self.shell = QLineEdit(raw.get("shell_linux", "/bin/bash"))
        self.editor = QLineEdit(raw.get("editor", ""))
        self.editor.setPlaceholderText("kate --line {line} {file}")
        f2.addRow("", self.confirm)
        f2.addRow("", self.dry_run)
        f2.addRow(T.SET_CMD_TIMEOUT, self.timeout)
        f2.addRow(T.SET_STOP_GRACE, self.grace)
        f2.addRow(T.SET_SHELL, self.shell)
        f2.addRow(T.SET_EDITOR, self.editor)
        tabs.addTab(launch, T.SET_TAB_LAUNCH)

        # --- Sürücüler ---
        self.drives = DrivesTable(raw.get("drives") or {}, os_name)
        tabs.addTab(self.drives, T.SET_TAB_DRIVES)

        # --- Gelişmiş ---
        adv = QWidget()
        f3 = QFormLayout(adv)
        self.sgdb = QLineEdit(raw.get("steamgriddb_api_key", ""))
        self.sgdb.setEchoMode(QLineEdit.EchoMode.Password)
        self.sgdb.setPlaceholderText("steamgriddb.com → Preferences → API")
        self.dual_boot = combo([("auto", T.SET_DUALBOOT_AUTO), ("on", T.SET_DUALBOOT_ON), ("off", T.SET_DUALBOOT_OFF)],
                               raw.get("dual_boot", "auto"))
        self.reboot_target = QLineEdit(raw.get("reboot_target", ""))
        self.reboot_target.setPlaceholderText(T.BOOT_AUTO)
        self.vr_runtime = combo([("auto", T.SET_VR_AUTO), *((rid, name) for rid, name in RUNTIME_NAMES.items()),
                                 ("none", T.SET_VR_NONE)], raw.get("vr_runtime", "auto"))
        self.vr_headset_warning = QCheckBox(T.SET_VR_HEADSET_WARN)
        self.vr_headset_warning.setChecked(bool(raw.get("vr_headset_warning", True)))
        self.disk_warn = QSpinBox()
        self.disk_warn.setRange(0, 50)
        self.disk_warn.setSuffix(" %")
        self.disk_warn.setValue(int(raw.get("disk_warn_percent", 10)))
        self.recent = QSpinBox()
        self.recent.setRange(0, 30)
        self.recent.setValue(int(raw.get("recent_limit", 8)))
        self.log_lines = QSpinBox()
        self.log_lines.setRange(100, 100000)
        self.log_lines.setValue(int(raw.get("log_max_lines", 5000)))
        self.refresh = QDoubleSpinBox()
        self.refresh.setRange(1, 600)
        self.refresh.setSuffix(" s")
        self.refresh.setValue(float(raw.get("status_refresh_seconds", 5)))
        f3.addRow(T.SET_SGDB, self.sgdb)
        if os_name != "macos":  # ⏻ düğmesi macOS'te yok
            f3.addRow(T.SET_DUALBOOT, self.dual_boot)
            f3.addRow(T.SET_REBOOT_TARGET, self.reboot_target)
        if os_name != "macos":
            f3.addRow(T.SET_VR_RUNTIME, self.vr_runtime)
            f3.addRow("", self.vr_headset_warning)
        f3.addRow(T.SET_DISK_WARN, self.disk_warn)
        f3.addRow(T.SET_RECENT, self.recent)
        f3.addRow(T.SET_LOG_LINES, self.log_lines)
        f3.addRow(T.SET_REFRESH, self.refresh)
        self.discord = check(T.SET_DISCORD, raw.get("discord_presence", False))
        self.discord_id = QLineEdit(raw.get("discord_client_id", ""))
        self.discord_id.setPlaceholderText(T.SET_DISCORD_ID_HINT)
        self.plugins = check(T.SET_PLUGINS, raw.get("plugins_enabled", False))
        self.plugins.setToolTip(T.SET_PLUGINS_TIP)
        f3.addRow("", self.discord)
        f3.addRow(T.SET_DISCORD_ID, self.discord_id)
        f3.addRow("", self.plugins)
        self.hltb = QCheckBox(T.SET_HLTB)
        self.hltb.setChecked(bool(raw.get("hltb", True)))
        self.clips = QCheckBox(T.SET_CLIPS)
        self.clips.setChecked(bool(raw.get("clips", False)))
        self.clips.setToolTip(T.SET_CLIPS_TIP)
        self.steam_key = QLineEdit(raw.get("steam_api_key", ""))
        self.steam_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.steam_key.setPlaceholderText("steamcommunity.com/dev/apikey")
        self.steam_id = QLineEdit(raw.get("steam_id", ""))
        self.steam_id.setPlaceholderText("7656119…")
        self.steam_id.setToolTip(T.SET_STEAM_ID_TIP)
        f3.addRow("", self.hltb)
        if os_name == "linux":
            f3.addRow("", self.clips)
        f3.addRow(T.SET_STEAM_KEY, self.steam_key)
        f3.addRow(T.SET_STEAM_ID, self.steam_id)
        tabs.addTab(adv, T.SET_TAB_ADVANCED)

        self.error = QLabel()
        self.error.setObjectName("FormError")
        self.error.setWordWrap(True)
        self.error.hide()
        lay.addWidget(self.error)
        buttons = QDialogButtonBox()
        save = QPushButton(T.ED_SAVE)
        save.setObjectName("Primary")
        save.clicked.connect(self._save)
        cancel = QPushButton(T.DLG_CANCEL)
        cancel.clicked.connect(self.reject)
        buttons.addButton(save, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(cancel, QDialogButtonBox.ButtonRole.RejectRole)
        lay.addWidget(buttons)

    def collect(self) -> dict[str, Any]:
        r = copy.deepcopy(self.raw)
        r.update({
            "language": self.language.currentData(), "theme": self.theme.currentData(),
            "view": self.view.currentData(), "sort": self.sort.currentData(),
            "animations": self.animations.isChecked(), "minimize_to_tray": self.tray.isChecked(),
            "notifications": self.notifications.isChecked(), "check_updates": self.updates.isChecked(),
            "auto_update": self.auto_update.isChecked(),
            "background": self.background.currentData(),
            "quick_hotkey": self.hotkey.text().strip().lower().replace(" ", ""),
            "overlay_hotkey": self.overlay_hotkey.text().strip().lower().replace(" ", ""),
            "clip_hotkey": self.clip_hotkey.text().strip().lower().replace(" ", ""),
            "home_dashboard": self.home_dashboard.isChecked(), "hltb": self.hltb.isChecked(),
            "clips": self.clips.isChecked(), "steam_api_key": self.steam_key.text().strip(),
            "steam_id": "".join(c for c in self.steam_id.text() if c.isdigit()),
            "hide_unsupported": self.hide_unsupported.isChecked(),
            "accent": self.accent.currentData(), "font_scale": float(self.font_scale.currentData()),
            "card_scale": float(self.card_scale.currentData()),
            "detect_external": self.detect_external.isChecked(), "protondb": self.protondb.isChecked(),
            "gamepad": self.gamepad.isChecked(), "discord_presence": self.discord.isChecked(),
            "discord_client_id": "".join(c for c in self.discord_id.text() if c.isdigit()),
            "plugins_enabled": self.plugins.isChecked(),
            "confirm_dangerous": self.confirm.isChecked(), "dry_run": self.dry_run.isChecked(),
            "command_timeout": self.timeout.value(), "stop_grace_seconds": self.grace.value(),
            "shell_linux": self.shell.text().strip() or "/bin/bash", "editor": self.editor.text().strip(),
            "steamgriddb_api_key": self.sgdb.text().strip(), "reboot_target": self.reboot_target.text().strip(),
            "dual_boot": self.dual_boot.currentData(),
            "vr_runtime": self.vr_runtime.currentData(),
            "vr_headset_warning": self.vr_headset_warning.isChecked(),
            "disk_warn_percent": self.disk_warn.value(), "recent_limit": self.recent.value(),
            "log_max_lines": self.log_lines.value(), "status_refresh_seconds": self.refresh.value(),
        })
        comments = {k: v for k, v in (self.raw.get("drives") or {}).items() if k.startswith("_")}
        r["drives"] = {**comments, **self.drives.drives()}
        return r

    def _save(self) -> None:
        from ..core.schema import SETTINGS_SCHEMA, validate

        data = self.collect()
        errs = validate(data, SETTINGS_SCHEMA)
        if errs:
            self.error.setText("⚠ " + "\n⚠ ".join(str(e) for e in errs[:6]))
            self.error.show()
            return
        self.language_changed = data.get("language") != self.raw.get("language")
        self.autostart_wanted = self.autostart.isChecked()
        self.result = data
        self.accept()


def help_text() -> str:
    return T.HELP_TEXT


__all__ = ["SettingsDialog", "DrivesTable", "help_text", "Qt"]
