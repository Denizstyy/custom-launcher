"""📱 Telefondan kumanda (mixin): kumanda sunucusunu açıp kapatır, eşleşme penceresi (QR kod) gösterir.

Sunucu ayrı bir thread'de çalışır; kartların anlık görüntüsü GUI thread'inde hazırlanır ve başlat /
durdur istekleri sinyalle GUI thread'ine geçirilir (Qt nesnelerine başka thread'den dokunulmaz).
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from .. import strings as T
from ..core import pcctl, qr, remote
from ..paths import APP_DIR
from ..core.models import CATEGORY_ICONS, category_label


APK_URL = "https://github.com/Denizstyy/custom-launcher/releases/latest/download/CustomLauncher-Remote-Android.apk"


class _RemoteSignals(QObject):
    action = Signal(str, str)   # öğe, start|stop


def qr_pixmap(text: str, scale: int = 8, quiet: int = 4) -> QPixmap:
    matrix = qr.encode(text)
    n = len(matrix)
    size = (n + 2 * quiet) * scale
    img = QImage(size, size, QImage.Format.Format_RGB32)
    img.fill(QColor("white"))
    p = QPainter(img)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("black"))
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                p.drawRect((x + quiet) * scale, (y + quiet) * scale, scale, scale)
    p.end()
    return QPixmap.fromImage(img)


class RemoteMixin:
    def _setup_remote(self) -> None:
        self._remote: remote.RemoteServer | None = None
        self._remote_items: list[dict] = []
        self._remote_sig = _RemoteSignals(self)
        self._remote_sig.action.connect(self._on_remote_action)
        self._remote_timer = QTimer(self)
        self._remote_timer.timeout.connect(self._refresh_remote_snapshot)
        self._apply_remote()

    # ------------------------------------------------------------------ #
    # Sunucu
    # ------------------------------------------------------------------ #
    def _remote_caps(self) -> tuple[bool, bool]:
        st = self.ctx.settings
        return bool(st.remote_pc), bool(st.remote_screen)

    def _apply_remote(self) -> None:
        st = self.ctx.settings
        want = bool(st.remote_enabled)
        caps_changed = self._remote is not None and getattr(self, "_remote_caps_on", None) != self._remote_caps()
        if self._remote is not None and (not want or self._remote.port != st.remote_port or caps_changed):
            self._remote.stop()
            self._remote = None
            self._remote_timer.stop()
        if want and self._remote is None:
            self._refresh_remote_snapshot()
            token = remote.load_token(self.ctx.data_dir)
            pc_on, screen_on = self._remote_caps()
            srv = remote.RemoteServer(st.remote_port, token, APP_DIR / "assets" / "remote",
                                      provider=lambda: self._remote_items, action=self._remote_request,
                                      pc=self._remote_pc if pc_on and hasattr(self, "_remote_pc") else None,
                                      screen=self._remote_screen if screen_on and hasattr(self, "_remote_screen") else None,
                                      groups=self._remote_groups if hasattr(self, "_remote_groups") else None,
                                      group_action=self._remote_group_action if hasattr(self, "_remote_group_action") else None,
                                      stream=self._remote_stream if hasattr(self, "_remote_stream") else None)
            try:
                srv.start()
            except OSError as exc:
                self._log_system(T.RM_PORT_BUSY.format(p=st.remote_port, e=exc))
                return
            self._remote = srv
            self._remote_caps_on = (pc_on, screen_on)
            self._remote_timer.start(1500)
            self._log_system(T.RM_STARTED.format(u=f"http://{remote.lan_ip()}:{srv.port}"))

    def _shutdown_remote(self) -> None:
        if getattr(self, "_remote", None) is not None:
            self._remote.stop()
            self._remote = None

    def _refresh_remote_snapshot(self) -> None:
        os_name = self.ctx.os_name
        out = []
        for item in self.ctx.items:
            profile = item.profile_for(os_name)
            card = self.cards.get(item.id) if hasattr(self, "cards") else None
            status = card.status_badge.text().lstrip("● ").strip() if card is not None else ""
            ready = card is not None and card.status_badge.property("status") in ("ready", "running")
            emoji = item.icon if item.icon and len(item.icon) <= 3 else CATEGORY_ICONS.get(item.category, "•")
            out.append({
                "id": item.id, "name": item.name, "category": category_label(item.category), "icon": emoji,
                "running": self.ctx.runner.is_running(item.id), "available": profile is not None,
                "status": status, "ready": ready, "favorite": item.favorite, "vr": item.is_vr,
                "android": bool(profile and profile.type == "android"),
            })
        self._remote_items = out  # tek atama: sunucu thread'i her zaman tutarlı bir liste görür
        if hasattr(self, "snapshot_remote_groups"):
            self.snapshot_remote_groups()

    def _remote_request(self, item_id: str, verb: str) -> str | None:
        """Sunucu thread'inden çağrılır: yalnızca sinyal yayar."""
        entry = next((it for it in self._remote_items if it["id"] == item_id), None)
        if entry is None:
            return "unknown_item"
        if verb == "start" and not entry["available"]:
            return "not_available"
        self._remote_sig.action.emit(item_id, verb)
        return None

    def _on_remote_action(self, item_id: str, verb: str) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        self.log_panel.append(item_id, "info", T.RM_FROM_PHONE.format(a=T.BTN_START if verb == "start" else T.BTN_STOP))
        if verb == "start":
            self.request_start(item_id)
        elif self.ctx.runner.is_running(item_id):
            self.ctx.runner.stop(item_id)
        self._refresh_remote_snapshot()

    # ------------------------------------------------------------------ #
    # Eşleşme penceresi
    # ------------------------------------------------------------------ #
    def show_remote(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(T.RM_TITLE)
        dlg.resize(470, 760)
        lay = QVBoxLayout(dlg)
        intro = QLabel(T.RM_INTRO)
        intro.setWordWrap(True)
        intro.setObjectName("WizardText")
        lay.addWidget(intro)
        enabled = QCheckBox(T.RM_ENABLE)
        enabled.setChecked(bool(self.ctx.settings.remote_enabled))
        lay.addWidget(enabled)
        row = QHBoxLayout()
        row.addWidget(QLabel(T.RM_PORT))
        port = QSpinBox()
        port.setRange(1024, 65535)
        port.setValue(int(self.ctx.settings.remote_port))
        row.addWidget(port)
        row.addStretch(1)
        lay.addLayout(row)
        ts_ip = pcctl.tailscale_ip()
        away = QCheckBox(T.RM_TAILSCALE if ts_ip else T.RM_TAILSCALE_NONE)
        away.setEnabled(bool(ts_ip))
        away.setToolTip(T.RM_TAILSCALE_TIP)
        lay.addWidget(away)
        qr_label = QLabel()
        qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(qr_label, 1)
        url_edit = QLineEdit()
        url_edit.setReadOnly(True)
        lay.addWidget(url_edit)
        note = QLabel(T.RM_NOTE)
        note.setWordWrap(True)
        note.setObjectName("WizardText")
        lay.addWidget(note)
        st = self.ctx.settings
        pc_box = QCheckBox(T.RM_PC)
        pc_box.setChecked(st.remote_pc)
        pc_box.setToolTip(T.RM_PC_TIP)
        screen_box = QCheckBox(T.RM_SCREEN)
        screen_box.setChecked(st.remote_screen)
        notify_box = QCheckBox(T.RM_NOTIFY)
        notify_box.setChecked(st.remote_notify)
        for w in (pc_box, screen_box, notify_box):
            lay.addWidget(w)
        app_link = QLabel(T.RM_APP.format(u=APK_URL))
        app_link.setWordWrap(True)
        app_link.setOpenExternalLinks(True)
        app_link.setObjectName("WizardText")
        lay.addWidget(app_link)
        renew = QPushButton(T.RM_RENEW)
        renew.setToolTip(T.RM_RENEW_TIP)
        buttons = QDialogButtonBox()
        buttons.addButton(renew, QDialogButtonBox.ButtonRole.ActionRole)
        close = buttons.addButton(T.DLG_CLOSE, QDialogButtonBox.ButtonRole.RejectRole)
        close.clicked.connect(dlg.reject)
        lay.addWidget(buttons)

        def refresh() -> None:
            on = self._remote is not None
            qr_label.setVisible(on)
            url_edit.setVisible(on)
            renew.setEnabled(on)
            if on:
                ip = ts_ip if away.isChecked() and ts_ip else remote.lan_ip()
                url = remote.pairing_url(ip, self._remote.port, self._remote.token)
                qr_label.setPixmap(qr_pixmap(url, scale=7))
                url_edit.setText(url)

        def apply() -> None:
            self._save_remote_settings(enabled.isChecked(), port.value())
            refresh()

        def do_renew() -> None:
            if QMessageBox.question(dlg, T.RM_TITLE, T.RM_RENEW_CONFIRM) != QMessageBox.StandardButton.Yes:
                return
            remote.save_token(self.ctx.data_dir, remote.new_token())
            self._shutdown_remote()
            self._apply_remote()
            refresh()

        def save_caps() -> None:
            self._save_settings_patch({"remote_pc": pc_box.isChecked(), "remote_screen": screen_box.isChecked(),
                                       "remote_notify": notify_box.isChecked()})
            refresh()

        for w in (pc_box, screen_box, notify_box):
            w.toggled.connect(lambda _c: save_caps())
        away.toggled.connect(lambda _c: refresh())
        enabled.toggled.connect(lambda _c: apply())
        port.editingFinished.connect(apply)
        renew.clicked.connect(do_renew)
        refresh()
        dlg.exec()

    # ------------------------------------------------------------------ #
    # 📡 Bu bilgisayarı uzaktan aç (Wake-on-LAN yardımcısı)
    # ------------------------------------------------------------------ #
    def show_wake_help(self) -> None:
        from PySide6.QtWidgets import QApplication, QTextBrowser

        from ..core import wol

        iface = wol.this_computer(remote.lan_ip())
        dlg = QDialog(self)
        dlg.setWindowTitle(T.WK_TITLE)
        dlg.resize(560, 600)
        lay = QVBoxLayout(dlg)
        body = QTextBrowser()
        body.setOpenExternalLinks(True)
        if iface is None:
            info = f"<p><b>{T.WK_NO_IFACE}</b></p>"
        else:
            info = (f"<table cellpadding='4'><tr><td>{T.WK_MAC}</td><td><b style='font-size:15pt'>{iface.mac}</b></td></tr>"
                    f"<tr><td>{T.WK_IP}</td><td>{iface.ipv4 or '-'}</td></tr>"
                    f"<tr><td>{T.WK_BCAST}</td><td>{iface.broadcast or '255.255.255.255'}</td></tr>"
                    f"<tr><td>{T.WK_IFACE}</td><td>{iface.name}</td></tr></table>")
        steps = {"windows": T.WK_STEPS_WINDOWS, "linux": T.WK_STEPS_LINUX, "macos": T.WK_STEPS_MACOS}[self.ctx.os_name]
        if self.ctx.os_name == "linux" and iface is not None:
            steps = steps.replace("IFACE", iface.name)
        body.setHtml(f"<p>{T.WK_INTRO}</p>{info}<h3>{T.WK_HOW}</h3>{steps}<h3>{T.WK_WAKE}</h3>{T.WK_WAKE_TEXT}")
        lay.addWidget(body, 1)
        buttons = QDialogButtonBox()
        if iface is not None:
            copy = buttons.addButton(T.WK_COPY, QDialogButtonBox.ButtonRole.ActionRole)
            copy.clicked.connect(lambda: QApplication.clipboard().setText(iface.mac))
        close = buttons.addButton(T.DLG_CLOSE, QDialogButtonBox.ButtonRole.RejectRole)
        close.clicked.connect(dlg.reject)
        lay.addWidget(buttons)
        dlg.exec()

    def _save_remote_settings(self, enabled: bool, port: int) -> None:
        raw = self.ctx.config.raw_settings()
        raw["remote_enabled"] = enabled
        raw["remote_port"] = port
        self.ctx.config.write_settings(raw)
        self.ctx.settings.remote_enabled = enabled
        self.ctx.settings.remote_port = port
        self._apply_remote()
