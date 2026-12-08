"""Öğe düzenleyici: apps.json'u elle yazmadan kart ekleme / düzenleme / çoğaltma.

Ham JSON üzerinde çalışır; formda olmayan alanlar ve '_' ile başlayan yorumlar korunur.
Diğer işletim sisteminin diskinden seçilen dosya yolları otomatik olarak sürücü takma adına
çevrilir (ör. /run/media/.../Games/x.exe → ${WIN_C}/Games/x.exe) ve iki OS'te de çalışır.
"""

from __future__ import annotations

import copy
import shlex
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTime
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTimeEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import strings as T
from ..core.config import slugify
from ..core.games import to_alias_path
from ..core.models import CATEGORIES, OS_ICONS, OS_LABELS, OS_NAMES, PROFILE_TYPES, DriveSpec, category_label, is_posix
from ..core.schema import ITEM_SCHEMA, validate

_TYPE_LABELS = {
    "executable": ("Program (çalıştırılabilir dosya)", "Program (executable)"),
    "command": ("Kabuk komutu", "Shell command"),
    "script": ("Betik dosyası", "Script file"),
    "url": ("Web adresi / URL", "Web address / URL"),
    "docker": ("Docker konteyneri (hedef: konteyner adı)", "Docker container (target: container name)"),
    "compose": ("Docker Compose (hedef: compose dosyası)", "Docker Compose (target: compose file)"),
    "systemd": ("systemd servisi (hedef: birim adı)", "systemd service (target: unit name)"),
    "ssh": ("SSH bağlantısı (hedef: kullanıcı@sunucu)", "SSH connection (target: user@host)"),
    "wol": ("📡 Uyandır (Wake-on-LAN, hedef: MAC adresi)", "📡 Wake up (Wake-on-LAN, target: MAC address)"),
    "android": ("🤖 Android uygulaması (hedef: paket adı, ör. com.spotify.music)",
                "🤖 Android app (target: package name, e.g. com.spotify.music)"),
}


def _lines(widget: QPlainTextEdit) -> list[str]:
    return [line.strip() for line in widget.toPlainText().splitlines() if line.strip()]


class _PathField(QWidget):
    """Metin kutusu + 'Gözat' butonu; seçilen yol sürücü takma adına çevrilir."""

    def __init__(self, convert, directory: bool = False, image: bool = False):
        super().__init__()
        self._convert = convert
        self._directory = directory
        self._image = image
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit()
        btn = QToolButton()
        btn.setText("…")
        btn.setToolTip(T.ED_BROWSE)
        btn.clicked.connect(self._browse)
        lay.addWidget(self.edit, 1)
        lay.addWidget(btn)

    def _browse(self) -> None:
        start = self.edit.text() if Path(self.edit.text()).exists() else str(Path.home())
        if self._directory:
            path = QFileDialog.getExistingDirectory(self, T.ED_BROWSE, start)
        else:
            filt = "Images (*.png *.jpg *.jpeg *.svg *.ico *.webp)" if self._image else ""
            path, _sel = QFileDialog.getOpenFileName(self, T.ED_BROWSE, start, filt)
        if path:
            self.edit.setText(self._convert(path))

    def text(self) -> str:
        return self.edit.text().strip()

    def setText(self, text: str) -> None:  # noqa: N802
        self.edit.setText(text)


class ProfileEditor(QWidget):
    """Tek bir işletim sistemi profilinin formu."""

    def __init__(self, os_name: str, raw: dict[str, Any] | None, drives: dict[str, DriveSpec], convert):
        super().__init__()
        self.os_name = os_name
        self.original = copy.deepcopy(raw) if raw else {}
        outer = QVBoxLayout(self)
        self.enabled = QCheckBox(T.ED_PROFILE_ENABLED.format(o=OS_LABELS[os_name]))
        self.enabled.setChecked(raw is not None)
        outer.addWidget(self.enabled)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.body = QWidget()
        form = QFormLayout(self.body)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        scroll.setWidget(self.body)
        outer.addWidget(scroll, 1)

        from ..i18n import _

        self.type = QComboBox()
        for t in PROFILE_TYPES:
            self.type.addItem(_(*_TYPE_LABELS[t]), t)
        self.target = _PathField(convert)
        self.args = QLineEdit()
        self.args.setPlaceholderText(T.ED_ARGS_HINT)
        self.working_dir = _PathField(convert, directory=True)
        self.env = QPlainTextEdit()
        self.env.setPlaceholderText("KEY=value")
        self.env.setFixedHeight(54)
        self.pre = QPlainTextEdit()
        self.pre.setPlaceholderText(T.ED_ONE_PER_LINE)
        self.pre.setFixedHeight(54)
        self.post = QPlainTextEdit()
        self.post.setPlaceholderText(T.ED_ONE_PER_LINE)
        self.post.setFixedHeight(54)
        self.require_mount = QComboBox()
        self.require_mount.setEditable(True)
        self.require_mount.addItem("")
        for name, spec in drives.items():
            self.require_mount.addItem(name, name)
            self.require_mount.setItemData(self.require_mount.count() - 1, spec.display, Qt.ItemDataRole.ToolTipRole)
        self.check_path = _PathField(convert)
        self.interpreter = QLineEdit()
        self.interpreter.setPlaceholderText("wine, python3, pwsh -File …")
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(0, 86400)
        self.timeout.setSpecialValueText(T.ED_NONE)
        self.timeout.setSuffix(" s")
        self.restart_on_crash = QCheckBox(T.ED_RESTART_ON_CRASH)
        self.health_port = QSpinBox()
        self.health_port.setRange(0, 65535)
        self.health_port.setSpecialValueText(T.ED_NONE)
        self.health_url = QLineEdit()
        self.health_url.setPlaceholderText("http://127.0.0.1:8000/health")
        self.health_restart = QCheckBox(T.ED_HEALTH_RESTART)

        form.addRow(T.ED_TYPE, self.type)
        form.addRow(T.ED_TARGET, self.target)
        form.addRow(T.ED_ARGS, self.args)
        form.addRow(T.ED_WORKDIR, self.working_dir)
        form.addRow(T.ED_ENV, self.env)
        form.addRow(T.ED_PRE, self.pre)
        form.addRow(T.ED_POST, self.post)
        form.addRow(T.ED_REQUIRE_MOUNT, self.require_mount)
        form.addRow(T.ED_CHECK_PATH, self.check_path)
        form.addRow(T.ED_INTERPRETER, self.interpreter)
        form.addRow(T.ED_TIMEOUT, self.timeout)
        form.addRow("", self.restart_on_crash)
        self.env_file = _PathField(convert)
        self.env_file.edit.setPlaceholderText(".env")
        self.gpu = QComboBox()
        for value, label in ((None, T.ED_GPU_DEFAULT), ("discrete", T.ED_GPU_DISCRETE), ("integrated", T.ED_GPU_INTEGRATED)):
            self.gpu.addItem(label, value)
        self.priority = QComboBox()
        for value, label in ((None, T.ED_PRIO_NORMAL), ("low", T.ED_PRIO_LOW), ("below", T.ED_PRIO_BELOW),
                             ("above", T.ED_PRIO_ABOVE), ("high", T.ED_PRIO_HIGH)):
            self.priority.addItem(label, value)
        self.run_as_admin = QCheckBox(T.ED_ADMIN)
        self.interactive = QCheckBox(T.ED_INTERACTIVE)
        form.addRow(T.ED_ENV_FILE, self.env_file)
        form.addRow(T.ED_GPU, self.gpu)
        form.addRow(T.ED_PRIORITY, self.priority)
        form.addRow("", self.run_as_admin)
        form.addRow("", self.interactive)
        self.terminal = QCheckBox(T.ED_TERMINAL)
        self.stop_command = QLineEdit()
        self.stop_command.setPlaceholderText("docker stop …")
        self.scope = QComboBox()
        self.scope.addItem(T.ED_SCOPE_USER, "user")
        self.scope.addItem(T.ED_SCOPE_SYSTEM, "system")
        form.addRow("", self.terminal)
        form.addRow(T.ED_STOP_COMMAND, self.stop_command)
        form.addRow(T.ED_SCOPE, self.scope)
        android_title = QLabel(T.ED_ANDROID_TITLE)
        android_title.setObjectName("FormSection")
        self.android_via = QComboBox()
        for value, label in (("auto", T.ED_ANDROID_AUTO), ("adb", T.ED_ANDROID_ADB), ("waydroid", "Waydroid (Linux)")):
            self.android_via.addItem(label, value)
        self.adb_device = QComboBox()
        self.adb_device.setEditable(True)
        self.adb_device.setToolTip(T.ED_ANDROID_DEVICE_TIP)
        self.adb_device.addItem("", "")
        self.mirror = QCheckBox(T.ED_ANDROID_MIRROR)
        self.mirror.setToolTip(T.ED_ANDROID_MIRROR_TIP)
        form.addRow(android_title)
        form.addRow(T.ED_ANDROID_VIA, self.android_via)
        form.addRow(T.ED_ANDROID_DEVICE, self.adb_device)
        form.addRow("", self.mirror)
        health_title = QLabel(T.ED_HEALTH_TITLE)
        health_title.setObjectName("FormSection")
        form.addRow(health_title)
        form.addRow(T.ED_HEALTH_PORT, self.health_port)
        form.addRow(T.ED_HEALTH_URL, self.health_url)
        form.addRow("", self.health_restart)

        # Linux'a özel: Windows programları (Wine/Proton) ve oyun araçları (#22, #23)
        self.runner = QComboBox()
        self.proton = QComboBox()
        self.prefix = _PathField(convert, directory=True)
        self.wrap_gamemode = QCheckBox("GameMode (gamemoderun)")
        self.wrap_mangohud = QCheckBox("MangoHud")
        self.wrap_gamescope = QCheckBox("gamescope")
        self.gamescope_args = QLineEdit()
        self.gamescope_args.setPlaceholderText("-f -W 1920 -H 1080 -r 144")
        if os_name == "linux":
            sec = QLabel(T.ED_WINE_TITLE)
            sec.setObjectName("FormSection")
            form.addRow(sec)
            for value, label in ((None, T.ED_NONE), ("wine", "Wine"), ("proton", "Proton"), ("umu", "umu-run (Proton, Steam'siz)")):
                self.runner.addItem(label, value)
            self.proton.setEditable(True)
            self.proton.addItem("", "")
            from ..core.games import list_proton_versions

            for name, path in list_proton_versions():
                self.proton.addItem(name, path)
            form.addRow(T.ED_RUNNER, self.runner)
            form.addRow(T.ED_PROTON, self.proton)
            form.addRow(T.ED_PREFIX, self.prefix)
            sec2 = QLabel(T.ED_TOOLS_TITLE)
            sec2.setObjectName("FormSection")
            form.addRow(sec2)
            form.addRow("", self.wrap_gamemode)
            form.addRow("", self.wrap_mangohud)
            form.addRow("", self.wrap_gamescope)
            form.addRow(T.ED_GAMESCOPE_ARGS, self.gamescope_args)

        self._load(raw or {})
        self.enabled.toggled.connect(self.body.setEnabled)
        self.body.setEnabled(self.enabled.isChecked())

    def _load(self, raw: dict[str, Any]) -> None:
        idx = self.type.findData(raw.get("type", "executable"))
        self.type.setCurrentIndex(max(idx, 0))
        self.target.setText(raw.get("target", ""))
        self.args.setText(shlex.join(raw.get("args") or []))
        self.working_dir.setText(raw.get("working_dir") or "")
        self.env.setPlainText("\n".join(f"{k}={v}" for k, v in (raw.get("env") or {}).items()))
        self.pre.setPlainText("\n".join(raw.get("pre_commands") or []))
        self.post.setPlainText("\n".join(raw.get("post_commands") or []))
        self.require_mount.setCurrentText(raw.get("require_mount") or "")
        self.check_path.setText(raw.get("check_path") or "")
        self.interpreter.setText(raw.get("interpreter") or "")
        self.timeout.setValue(float(raw.get("timeout") or 0))
        self.restart_on_crash.setChecked(bool(raw.get("restart_on_crash")))
        self.env_file.setText(raw.get("env_file") or "")
        self.gpu.setCurrentIndex(max(self.gpu.findData(raw.get("gpu")), 0))
        self.priority.setCurrentIndex(max(self.priority.findData(raw.get("priority")), 0))
        self.run_as_admin.setChecked(bool(raw.get("run_as_admin")))
        self.interactive.setChecked(bool(raw.get("interactive")))
        self.terminal.setChecked(bool(raw.get("terminal")))
        self.stop_command.setText(raw.get("stop_command") or "")
        self.scope.setCurrentIndex(max(self.scope.findData(raw.get("scope") or "user"), 0))
        self.android_via.setCurrentIndex(max(self.android_via.findData(raw.get("android_via") or "auto"), 0))
        self.adb_device.setCurrentText(raw.get("adb_device") or "")
        self.mirror.setChecked(bool(raw.get("mirror")))
        health = raw.get("health") or {}
        self.health_port.setValue(int(health.get("port") or 0))
        self.health_url.setText(health.get("url") or "")
        self.health_restart.setChecked(bool(health.get("restart")))
        if self.os_name == "linux":
            self.runner.setCurrentIndex(max(self.runner.findData(raw.get("runner")), 0))
            proton = raw.get("proton_path") or ""
            idx = self.proton.findData(proton)
            if idx >= 0:
                self.proton.setCurrentIndex(idx)
            else:
                self.proton.setEditText(proton)
            self.prefix.setText(raw.get("wine_prefix") or "")
            wrappers = raw.get("wrappers") or []
            self.wrap_gamemode.setChecked(any(w.split()[0] == "gamemoderun" for w in wrappers if w.strip()))
            self.wrap_mangohud.setChecked(any(w.split()[0] == "mangohud" for w in wrappers if w.strip()))
            gs = next((w for w in wrappers if w.strip().startswith("gamescope")), None)
            self.wrap_gamescope.setChecked(gs is not None)
            if gs:
                self.gamescope_args.setText(gs.strip()[len("gamescope"):].replace(" --", "").strip())

    def to_raw(self) -> dict[str, Any] | None:
        if not self.enabled.isChecked():
            return None
        raw = copy.deepcopy(self.original)

        def put(key: str, value: Any) -> None:
            if value in (None, "", [], {}, 0, 0.0, False):
                raw.pop(key, None)
            else:
                raw[key] = value

        raw["type"] = self.type.currentData()
        raw["target"] = self.target.text()
        try:
            args = shlex.split(self.args.text())
        except ValueError:
            args = self.args.text().split()
        put("args", args)
        put("working_dir", self.working_dir.text())
        env = {}
        for line in _lines(self.env):
            if "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
        put("env", env)
        put("pre_commands", _lines(self.pre))
        put("post_commands", _lines(self.post))
        put("require_mount", self.require_mount.currentText().strip())
        put("check_path", self.check_path.text())
        put("interpreter", self.interpreter.text().strip())
        put("timeout", self.timeout.value() or None)
        put("restart_on_crash", self.restart_on_crash.isChecked())
        put("env_file", self.env_file.text())
        put("gpu", self.gpu.currentData())
        put("priority", self.priority.currentData())
        put("run_as_admin", self.run_as_admin.isChecked())
        put("interactive", self.interactive.isChecked())
        put("terminal", self.terminal.isChecked())
        put("stop_command", self.stop_command.text().strip())
        put("scope", self.scope.currentData() if raw.get("type") == "systemd" and self.scope.currentData() != "user" else None)
        is_android = raw.get("type") == "android"
        via = self.android_via.currentData()
        put("android_via", via if is_android and via != "auto" else None)
        put("adb_device", self.adb_device.currentText().strip() if is_android else None)
        put("mirror", self.mirror.isChecked() if is_android else None)
        health = dict(raw.get("health") or {})
        for key, value in (("port", self.health_port.value() or None), ("url", self.health_url.text().strip() or None),
                           ("restart", self.health_restart.isChecked() or None)):
            if value is None:
                health.pop(key, None)
            else:
                health[key] = value
        if self.health_port.value() and "host" not in health:
            health.setdefault("host", "127.0.0.1")
        if not (health.get("port") or health.get("url")):
            health = {}
        put("health", health)
        if self.os_name == "linux":
            put("runner", self.runner.currentData())
            proton_text = self.proton.currentText().strip()
            proton_path = self.proton.currentData() if self.proton.findText(proton_text) >= 0 else proton_text
            put("proton_path", proton_path if raw.get("runner") in ("proton", "umu") else None)
            put("wine_prefix", self.prefix.text())
            wrappers = [w for w in (raw.get("wrappers") or [])
                        if w.strip() and w.split()[0] not in ("gamemoderun", "mangohud", "gamescope")]
            if self.wrap_gamemode.isChecked():
                wrappers.append("gamemoderun")
            if self.wrap_mangohud.isChecked():
                wrappers.append("mangohud")
            if self.wrap_gamescope.isChecked():
                wrappers.append(f"gamescope {self.gamescope_args.text().strip()}".strip())
            put("wrappers", wrappers)
        return raw


class ItemEditorDialog(QDialog):
    """Yeni öğe ekleme / mevcut öğeyi düzenleme penceresi. Sonuç: self.result_raw."""

    def __init__(self, parent: QWidget, raw: dict[str, Any] | None, drives: dict[str, DriveSpec],
                 os_name: str, title: str, all_items: list | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(720, 680)
        self.original = copy.deepcopy(raw) if raw else {}
        self.result_raw: dict[str, Any] | None = None
        self._id_touched = bool(raw and raw.get("id"))
        home = str(Path.home())

        def convert(path: str) -> str:
            alias = to_alias_path(path, drives, os_name)
            if alias == path.replace("\\", "/") and alias.startswith(home.replace("\\", "/")) and is_posix(os_name):
                alias = "${HOME}" + alias[len(home):]
            return alias

        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs, 1)

        general = QWidget()
        form = QFormLayout(general)
        self.name = QLineEdit(self.original.get("name", ""))
        self.item_id = QLineEdit(self.original.get("id", ""))
        self.item_id.setPlaceholderText(T.ED_ID_HINT)
        self.category = QComboBox()
        for cat in CATEGORIES:
            self.category.addItem(category_label(cat), cat)
        from ..core.models import normalize_category

        self.category.setCurrentIndex(max(self.category.findData(normalize_category(self.original.get("category", "Araç"))), 0))
        self.description = QLineEdit(self.original.get("description", ""))
        self.tags = QLineEdit(", ".join(self.original.get("tags") or []))
        self.tags.setPlaceholderText(T.ED_TAGS_HINT)
        self.icon = _PathField(convert, image=True)
        self.icon.setText(self.original.get("icon") or "")
        self.icon.edit.setPlaceholderText(T.ED_ICON_HINT)
        self.favorite = QCheckBox(T.FAV_ADD)
        self.favorite.setChecked(bool(self.original.get("favorite")))
        self.autostart = QCheckBox(T.ED_AUTOSTART)
        self.autostart.setChecked(bool(self.original.get("autostart")))
        self.vr = QCheckBox(T.ED_VR)
        self.vr.setToolTip(T.ED_VR_TIP)
        self.vr.setChecked(bool(self.original.get("vr")))
        self.os_override = QComboBox()
        for value, label in (("auto", T.ED_OS_AUTO), *((o, OS_LABELS[o]) for o in OS_NAMES)):
            self.os_override.addItem(label, value)
        self.os_override.setCurrentIndex(max(self.os_override.findData(self.original.get("os_override", "auto")), 0))
        form.addRow(T.ED_NAME, self.name)
        form.addRow(T.ED_ID, self.item_id)
        form.addRow(T.ED_CATEGORY, self.category)
        form.addRow(T.ED_DESCRIPTION, self.description)
        form.addRow(T.ED_TAGS, self.tags)
        form.addRow(T.ED_ICON, self.icon)
        form.addRow(T.ED_OS_OVERRIDE, self.os_override)
        form.addRow("", self.favorite)
        form.addRow("", self.autostart)
        form.addRow("", self.vr)
        tabs.addTab(general, T.ED_TAB_GENERAL)

        tabs.addTab(self._build_schedule_tab(convert), T.ED_TAB_SCHEDULE)
        tabs.addTab(self._build_rules_tab(all_items or []), T.ED_TAB_RULES)

        profiles = self.original.get("profiles") or {}
        self.profile_editors: dict[str, ProfileEditor] = {}
        # Aktif OS sekmesi önce gelsin
        for os_key in sorted(OS_NAMES, key=lambda o: o != os_name):
            raw_profile = profiles.get(os_key)
            if not profiles and os_key == os_name:
                raw_profile = {"type": "executable", "target": ""}
            editor = ProfileEditor(os_key, raw_profile, drives, convert)
            self.profile_editors[os_key] = editor
            tabs.addTab(editor, f"{OS_ICONS[os_key]} {OS_LABELS[os_key]}")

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

        self.name.textEdited.connect(self._auto_id)
        self.item_id.textEdited.connect(lambda _t: setattr(self, "_id_touched", True))
        self.name.setFocus()

    def _build_rules_tab(self, all_items: list) -> QWidget:
        """Bağımlılıklar (#30), önce kapat (#26), internet (#29), günlük süre sınırı (#28)."""
        w = QWidget()
        lay = QVBoxLayout(w)
        own_id = self.original.get("id")

        def checklist(selected: list[str]) -> QListWidget:
            lst = QListWidget()
            for it in all_items:
                if it.id == own_id:
                    continue
                row = QListWidgetItem(it.name)
                row.setData(Qt.ItemDataRole.UserRole, it.id)
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(Qt.CheckState.Checked if it.id in selected else Qt.CheckState.Unchecked)
                lst.addItem(row)
            return lst

        lists = QHBoxLayout()
        left, right = QVBoxLayout(), QVBoxLayout()
        for box, title, hint in ((left, T.ED_REQUIRES, T.ED_REQUIRES_HINT), (right, T.ED_CLOSE_BEFORE, T.ED_CLOSE_BEFORE_HINT)):
            lbl = QLabel(title)
            lbl.setObjectName("FormSection")
            h = QLabel(hint)
            h.setObjectName("CardMeta")
            h.setWordWrap(True)
            box.addWidget(lbl)
            box.addWidget(h)
        self.requires_list = checklist(list(self.original.get("requires") or []))
        self.close_list = checklist(list(self.original.get("close_before") or []))
        left.addWidget(self.requires_list)
        right.addWidget(self.close_list)
        lists.addLayout(left)
        lists.addLayout(right)
        lay.addLayout(lists, 1)
        form = QFormLayout()
        self.requires_network = QCheckBox(T.ED_REQUIRES_NETWORK)
        self.requires_network.setChecked(bool(self.original.get("requires_network")))
        self.daily_limit = QSpinBox()
        self.daily_limit.setRange(0, 24 * 60)
        self.daily_limit.setSuffix(T.ED_MINUTES_SUFFIX)
        self.daily_limit.setSpecialValueText(T.ED_UNLIMITED)
        self.daily_limit.setValue(int(self.original.get("daily_limit_minutes") or 0))
        form.addRow("", self.requires_network)
        form.addRow(T.ED_DAILY_LIMIT, self.daily_limit)
        lay.addLayout(form)
        return w

    @staticmethod
    def _checked_ids(lst: QListWidget) -> list[str]:
        return [lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lst.count())
                if lst.item(i).checkState() == Qt.CheckState.Checked]

    def _build_schedule_tab(self, convert) -> QWidget:
        """Zamanlanmış başlat/durdur kuralları (#27) ve oyun kayıt klasörleri (#48)."""
        w = QWidget()
        lay = QVBoxLayout(w)
        sec = QLabel(T.ED_SCHEDULE_TITLE)
        sec.setObjectName("FormSection")
        lay.addWidget(sec)
        hint = QLabel(T.ED_SCHEDULE_HINT)
        hint.setObjectName("CardMeta")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        rules = list(self.original.get("schedule") or [])
        self.schedule_rows = []
        day_names = T.ED_DAYS.split(",")
        for idx in range(3):
            rule = rules[idx] if idx < len(rules) else None
            row = QHBoxLayout()
            enabled = QCheckBox()
            enabled.setChecked(rule is not None)
            time_edit = QTimeEdit()
            time_edit.setDisplayFormat("HH:mm")
            if rule:
                time_edit.setTime(QTime.fromString(rule.get("time", "00:00"), "HH:mm"))
            action = QComboBox()
            action.addItem(T.ED_ACTION_START, "start")
            action.addItem(T.ED_ACTION_STOP, "stop")
            if rule:
                action.setCurrentIndex(max(action.findData(rule.get("action", "start")), 0))
            days = []
            selected_days = (rule or {}).get("days") or list(range(7))
            row.addWidget(enabled)
            row.addWidget(time_edit)
            row.addWidget(action)
            for d, name in enumerate(day_names):
                cb = QCheckBox(name)
                cb.setChecked(d in selected_days)
                days.append(cb)
                row.addWidget(cb)
            row.addStretch(1)
            lay.addLayout(row)
            self.schedule_rows.append((enabled, time_edit, action, days))

        sec2 = QLabel(T.ED_SAVES_TITLE)
        sec2.setObjectName("FormSection")
        lay.addSpacing(12)
        lay.addWidget(sec2)
        hint2 = QLabel(T.ED_SAVES_HINT)
        hint2.setObjectName("CardMeta")
        hint2.setWordWrap(True)
        lay.addWidget(hint2)
        self.saves = QPlainTextEdit("\n".join(self.original.get("saves") or []))
        self.saves.setFixedHeight(90)
        self.saves.setPlaceholderText("${HOME}/.local/share/Factorio/saves")
        lay.addWidget(self.saves)
        add = QPushButton(T.ED_SAVES_ADD)

        def add_folder() -> None:
            path = QFileDialog.getExistingDirectory(self, T.ED_BROWSE, str(Path.home()))
            if path:
                self.saves.appendPlainText(convert(path))

        add.clicked.connect(add_folder)
        lay.addWidget(add)
        self.backup_on_exit = QCheckBox(T.ED_SAVES_ON_EXIT)
        self.backup_on_exit.setChecked(bool(self.original.get("backup_saves_on_exit")))
        lay.addWidget(self.backup_on_exit)
        lay.addStretch(1)
        return w

    def _auto_id(self, text: str) -> None:
        if not self._id_touched:
            self.item_id.setText(slugify(text))

    def build_raw(self) -> dict[str, Any]:
        raw = copy.deepcopy(self.original)

        def put(key: str, value: Any) -> None:
            if value in (None, "", [], False):
                raw.pop(key, None)
            else:
                raw[key] = value

        raw["id"] = self.item_id.text().strip() or slugify(self.name.text())
        raw["name"] = self.name.text().strip()
        raw["category"] = self.category.currentData()
        put("description", self.description.text().strip())
        put("tags", [t.strip() for t in self.tags.text().split(",") if t.strip()])
        put("icon", self.icon.text())
        put("favorite", self.favorite.isChecked())
        put("autostart", self.autostart.isChecked())
        put("vr", self.vr.isChecked())
        override = self.os_override.currentData()
        put("os_override", None if override == "auto" else override)
        schedule = []
        for enabled, time_edit, action, days in self.schedule_rows:
            if enabled.isChecked():
                chosen = [d for d, cb in enumerate(days) if cb.isChecked()]
                rule = {"time": time_edit.time().toString("HH:mm"), "action": action.currentData()}
                if chosen and len(chosen) < 7:
                    rule["days"] = chosen
                schedule.append(rule)
        put("schedule", schedule)
        put("saves", _lines(self.saves))
        put("backup_saves_on_exit", self.backup_on_exit.isChecked())
        put("requires", self._checked_ids(self.requires_list))
        put("close_before", self._checked_ids(self.close_list))
        put("requires_network", self.requires_network.isChecked())
        put("daily_limit_minutes", self.daily_limit.value())
        profiles = {k: v for k, v in raw.get("profiles", {}).items() if k.startswith("_")}
        for os_key, editor in self.profile_editors.items():
            p = editor.to_raw()
            if p is not None:
                profiles[os_key] = p
        raw["profiles"] = profiles
        # Sözlükte alan sırası okunaklı kalsın
        order = ["id", "name", "description", "category", "tags", "favorite", "autostart", "vr", "os_override", "icon",
                 "requires", "close_before", "requires_network", "daily_limit_minutes",
                 "schedule", "saves", "backup_saves_on_exit", "profiles"]
        return {k: raw[k] for k in order if k in raw} | {k: v for k, v in raw.items() if k not in order}

    def _save(self) -> None:
        raw = self.build_raw()
        errs = validate(raw, ITEM_SCHEMA, raw.get("id") or "?")
        if errs:
            self.error.setText("⚠ " + "\n⚠ ".join(str(e) for e in errs[:6]))
            self.error.show()
            return
        self.result_raw = raw
        self.accept()
