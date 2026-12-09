"""v1.15 (mixin): oyun modu, performans kaydı, save aynası, profiller, zamanlayıcı, kart paylaşımı,
yıllık özet, kapaktan arka plan, her yerden açılan komut paleti ve telefondan bilgisayar kontrolü.

MainWindow'a karıştırılır; self, MainWindow örneğidir.
"""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
)

from .. import strings as T
from ..core import gamemode, pcctl, saves, share, wrapped
from ..core.errors import LauncherError
from ..core.models import Status
from .dialogs import show_error


class _PlaySignals(QObject):
    screen_request = Signal()          # sunucu thread'i → GUI thread'i: ekran görüntüsü
    pc_done = Signal(str, bool)        # eylem, başarılı mı (günlük için)


GAME_PERF_INTERVAL_MS = 5000


class PlayMixin:
    def _setup_play(self) -> None:
        self._gm = gamemode.GameMode(self.ctx.os_name)
        self._perf: dict[str, gamemode.SessionPerf] = {}
        self._hw: dict = {}
        self._hw_busy = False
        self._play_sig = _PlaySignals(self)
        self._play_sig.screen_request.connect(self._grab_screen)
        self._play_sig.pc_done.connect(self._on_pc_done)
        self._screen_lock = threading.Lock()
        self._screen_event = threading.Event()
        self._screen_bytes: bytes | None = None
        self._hotkey = None
        self.bridge.status.connect(self._play_on_status)
        self.bridge.finished.connect(self._play_on_finished)
        self._perf_timer = QTimer(self)
        self._perf_timer.timeout.connect(self._perf_tick)
        self._perf_timer.start(GAME_PERF_INTERVAL_MS)
        self._apply_play_settings()

    def _apply_play_settings(self) -> None:
        self._apply_background()
        self._apply_hotkey()

    # ================================================================== #
    # Başlatma öncesi: MangoHud + oyun modu
    # ================================================================== #
    def _before_launch(self, item, plan) -> None:
        st = self.ctx.settings
        if not gamemode.is_game(item):
            return
        env = gamemode.mangohud_env(self.ctx.os_name, plan.profile_type, st.mangohud)
        if env:
            plan.env.update(env)
            self.log_panel.append(item.id, "info", T.GM_MANGOHUD)
        if st.game_mode:
            self._enter_game_mode(item.id, item.name)

    def _enter_game_mode(self, key: str, name: str) -> None:
        st = self.ctx.settings
        was_on = self._gm.on
        keep = {p for i in self.ctx.runner.running_ids() if (p := self.ctx.runner.pid_of(i))}
        state = self._gm.enter(key, st.game_mode_close, st.game_mode_power, keep)
        if not was_on:
            closed = ", ".join(c.name for c in state.closed) or "-"
            self._log_system(T.GM_ON.format(n=name, c=closed, p=T.GM_POWER_ON if state.power_changed else "-"))

    def _leave_game_mode(self, key: str) -> None:
        st = self._gm.leave(key)
        if st is not None:
            self._log_system(T.GM_OFF.format(n=len(st.closed)))

    # ================================================================== #
    # Durum olayları: performans oturumu, oyun modu, save aynası
    # ================================================================== #
    def _play_on_status(self, item_id: str, status_value: str, _message: str) -> None:
        if status_value != Status.RUNNING.value or item_id in self._perf:
            return
        item = self.ctx.items_by_id.get(item_id)
        if item is not None and gamemode.is_game(item) and self.ctx.settings.perf_stats:
            self._perf[item_id] = gamemode.SessionPerf()

    def _play_on_finished(self, item_id: str, _code, runtime: float) -> None:
        perf = self._perf.pop(item_id, None)
        if perf is not None and runtime >= 30:
            summary = perf.summary()
            self.ctx.history.record_perf(item_id, summary)
            if summary:
                self.log_panel.append(item_id, "info", T.PF_LINE.format(**self._perf_fmt(summary)))
        if item_id in self._gm.active:
            self._leave_game_mode(item_id)

    def _perf_tick(self) -> None:
        if not self._perf:
            return
        temp = self._hw.get("cpu_temp")
        gpu = self._hw.get("gpu", (None, None))
        for item_id, perf in list(self._perf.items()):
            pid = self.ctx.runner.pid_of(item_id)
            usage = self._sampler.sample(pid) if pid else None
            if usage is not None:
                perf.add(usage.cpu, usage.rss, temp)
                perf.add_gpu(*gpu)
        if not self._hw_busy:  # sensörler (nvidia-smi, LibreHardwareMonitor) yavaş olabilir: arka planda oku
            self._hw_busy = True

            def work() -> None:
                try:
                    self._hw = {"cpu_temp": gamemode.cpu_temperature(), "gpu": gamemode.gpu_sample()}
                finally:
                    self._hw_busy = False

            threading.Thread(target=work, daemon=True, name="perf-sensors").start()

    @staticmethod
    def _perf_fmt(s: dict) -> dict:
        temp = f" · {s['peak_temp']:.0f} °C" if s.get("peak_temp") is not None else ""
        if s.get("avg_gpu") is not None:
            temp += f" · GPU %{s['avg_gpu']:.0f}/{s['peak_gpu']:.0f}"
        if s.get("peak_gpu_temp") is not None:
            temp += f" · GPU {s['peak_gpu_temp']:.0f} °C"
        return {"a": s.get("avg_cpu", 0), "p": s.get("peak_cpu", 0), "r": s.get("peak_ram_mb", 0), "t": temp}

    def show_item_perf(self, item_id: str) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        stats = self.ctx.history.get(item_id)
        if not stats.last_perf:
            QMessageBox.information(self, T.PF_TITLE, T.PF_NONE.format(n=item.name))
            return
        s = stats.last_perf
        text = T.PF_TEXT.format(n=item.name, when=(stats.last_run or "").replace("T", " "),
                                m=round((stats.last_runtime_s or 0) / 60), **self._perf_fmt(s))
        QMessageBox.information(self, T.PF_TITLE, text)

    def save_mirror_dir(self) -> Path | None:
        return saves.resolve_mirror(self.ctx.settings.save_mirror, self.ctx.resolver)

    # ================================================================== #
    # 🎮 Oyun modu ayarları
    # ================================================================== #
    def show_game_mode(self) -> None:
        st = self.ctx.settings
        dlg = QDialog(self)
        dlg.setWindowTitle(T.GM_TITLE)
        dlg.resize(560, 560)
        lay = QVBoxLayout(dlg)
        intro = QLabel(T.GM_INTRO)
        intro.setWordWrap(True)
        intro.setObjectName("WizardText")
        lay.addWidget(intro)
        enabled = QCheckBox(T.GM_ENABLE)
        enabled.setChecked(st.game_mode)
        power = QCheckBox(T.GM_POWER)
        power.setChecked(st.game_mode_power)
        power.setEnabled(self.ctx.os_name in ("windows", "linux"))
        lay.addWidget(enabled)
        lay.addWidget(power)
        lay.addWidget(QLabel(T.GM_CLOSE))
        names = QPlainTextEdit("\n".join(st.game_mode_close))
        names.setPlaceholderText("OneDrive\nchrome\nDiscord")
        lay.addWidget(names, 1)
        pick = QPushButton(T.GM_PICK)
        presets = QPushButton(T.GM_PRESETS)
        prow = QHBoxLayout()
        prow.addWidget(pick)
        prow.addWidget(presets)
        lay.addLayout(prow)
        lay.addWidget(QLabel(T.GM_PERF_HEAD))
        mango = QCheckBox(T.GM_MANGOHUD_OPT)
        mango.setChecked(st.mangohud)
        mango.setToolTip(T.GM_MANGOHUD_TIP)
        mango.setVisible(self.ctx.os_name == "linux")
        perf = QCheckBox(T.GM_PERF_OPT)
        perf.setChecked(st.perf_stats)
        lay.addWidget(mango)
        lay.addWidget(perf)
        form = QFormLayout()
        mirror = QLineEdit(st.save_mirror)
        mirror.setPlaceholderText(T.GM_MIRROR_HINT)
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        row = QHBoxLayout()
        row.addWidget(mirror, 1)
        row.addWidget(browse)
        form.addRow(T.GM_MIRROR, row)
        lay.addLayout(form)
        note = QLabel(T.GM_MIRROR_NOTE)
        note.setWordWrap(True)
        note.setObjectName("CardMeta")
        lay.addWidget(note)
        buttons = _save_cancel()
        lay.addWidget(buttons)

        def do_pick() -> None:
            try:
                import psutil

                running = sorted({gamemode.norm_name(p.info["name"] or "") for p in psutil.process_iter(["name"])}
                                 - gamemode.PROTECTED - {""})
            except Exception:  # noqa: BLE001
                running = []
            if not running:
                return
            choice, ok = QInputDialog.getItem(dlg, T.GM_TITLE, T.GM_PICK_TEXT, running, 0, True)
            if ok and choice.strip():
                current = names.toPlainText().strip()
                names.setPlainText(f"{current}\n{choice.strip()}".strip())

        def do_browse() -> None:
            path = QFileDialog.getExistingDirectory(dlg, T.GM_MIRROR, mirror.text() or str(Path.home()))
            if path:
                mirror.setText(path)

        def do_presets() -> None:
            have = set(gamemode.parse_names(names.toPlainText()))
            extra = [n for n in gamemode.PRESETS.get(self.ctx.os_name, []) if gamemode.norm_name(n) not in have]
            if extra:
                names.setPlainText((names.toPlainText().strip() + "\n" + "\n".join(extra)).strip())

        pick.clicked.connect(do_pick)
        presets.clicked.connect(do_presets)
        browse.clicked.connect(do_browse)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self._save_settings_patch({
            "game_mode": enabled.isChecked(), "game_mode_power": power.isChecked(),
            "game_mode_close": gamemode.parse_names(names.toPlainText()),
            "mangohud": mango.isChecked(), "perf_stats": perf.isChecked(), "save_mirror": mirror.text().strip(),
        })

    def _save_settings_patch(self, patch: dict) -> None:
        raw = self.ctx.config.raw_settings()
        raw.update(patch)
        try:
            self.ctx.config.write_settings(raw)
        except (OSError, LauncherError) as exc:
            show_error(self, T.SET_TITLE, exc if isinstance(exc, LauncherError) else LauncherError(str(exc)))
            return
        for key, value in patch.items():
            setattr(self.ctx.settings, key, value)
        self._apply_play_settings()
        if hasattr(self, "_apply_remote"):
            self._apply_remote()

    # ================================================================== #
    # 👥 Profiller (gruplar): önce kapat, oyun modu
    # ================================================================== #
    def _profile_before(self, group) -> None:
        for item_id in group.stop:
            if self.ctx.runner.is_running(item_id):
                self.ctx.runner.stop(item_id)
        if group.game_mode:
            self._enter_game_mode(f"group:{group.id}", group.name)

    def _profile_after_stop(self, group) -> None:
        if f"group:{group.id}" in self._gm.active:
            self._leave_game_mode(f"group:{group.id}")

    # ================================================================== #
    # ⏰ Genel zamanlayıcı
    # ================================================================== #
    def _run_global_rules(self, now: datetime) -> None:
        for action, target in saves.due_rules(self.ctx.settings.schedules, now):
            label = self._rule_target_name(action, target)
            self.notify(T.SCHED_TITLE, T.SC_FIRED.format(a=getattr(T, f"SC_A_{action.upper()}"), t=label))
            if action == "start" and target in self.ctx.items_by_id:
                self.request_start(target)
            elif action == "stop" and self.ctx.runner.is_running(target):
                self.ctx.runner.stop(target)
            elif action == "start_group":
                self.launch_group(target)
            elif action == "stop_group":
                self.stop_group(target)
            elif action in ("sleep", "shutdown"):
                ok = pcctl.perform(action, self.ctx.os_name)
                self._log_system(T.SC_POWER_LOG.format(a=getattr(T, f"SC_A_{action.upper()}"),
                                                       r=T.PC_OK if ok else T.PC_FAIL))

    def _rule_target_name(self, action: str, target: str) -> str:
        if action in ("start", "stop"):
            item = self.ctx.items_by_id.get(target)
            return item.name if item else target
        if action in ("start_group", "stop_group"):
            g = next((g for g in self.ctx.groups if g.id == target), None)
            return g.name if g else target
        return ""

    def show_scheduler(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(T.SC_TITLE)
        dlg.resize(780, 480)
        lay = QVBoxLayout(dlg)
        intro = QLabel(T.SC_INTRO)
        intro.setWordWrap(True)
        intro.setObjectName("WizardText")
        lay.addWidget(intro)
        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels([T.SC_COL_ON, T.SC_COL_TIME, T.SC_COL_DAYS, T.SC_COL_ACTION, T.SC_COL_TARGET])
        table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        lay.addWidget(table, 1)
        actions = ["start_group", "stop_group", "start", "stop", "sleep", "shutdown"]
        day_names = T.SC_DAYS.split(",")

        def targets_for(action: str) -> list[tuple[str, str]]:
            if action in ("start", "stop"):
                return [(i.id, i.name) for i in sorted(self.ctx.items, key=lambda i: i.name.casefold())]
            if action in ("start_group", "stop_group"):
                return [(g.id, g.name) for g in self.ctx.groups]
            return []

        def add_row(rule: dict) -> None:
            r = table.rowCount()
            table.insertRow(r)
            on = QCheckBox()
            on.setChecked(rule.get("enabled", True) is not False)
            table.setCellWidget(r, 0, on)
            t = QTimeEdit()
            t.setDisplayFormat("HH:mm")
            hh, _sep, mm = (rule.get("time") or "09:00").partition(":")
            from PySide6.QtCore import QTime

            t.setTime(QTime(int(hh or 9), int(mm or 0)))
            table.setCellWidget(r, 1, t)
            days = QLineEdit(",".join(day_names[d] for d in (rule.get("days") or []) if 0 <= d < 7))
            days.setPlaceholderText(T.SC_EVERY_DAY)
            days.setToolTip(T.SC_DAYS_TIP.format(d=", ".join(day_names)))
            table.setCellWidget(r, 2, days)
            act = QComboBox()
            for a in actions:
                act.addItem(getattr(T, f"SC_A_{a.upper()}"), a)
            act.setCurrentIndex(max(0, act.findData(rule.get("action", "start_group"))))
            table.setCellWidget(r, 3, act)
            tgt = QComboBox()
            table.setCellWidget(r, 4, tgt)

            def fill(_i: int = 0, keep: str | None = rule.get("target")) -> None:
                tgt.clear()
                opts = targets_for(act.currentData())
                tgt.setEnabled(bool(opts))
                for key, name in opts:
                    tgt.addItem(name, key)
                if keep:
                    tgt.setCurrentIndex(max(0, tgt.findData(keep)))

            act.currentIndexChanged.connect(lambda i: fill(i, None))
            fill()

        for rule in self.ctx.settings.schedules:
            add_row(rule)
        row = QHBoxLayout()
        add = QPushButton(T.SC_ADD)
        rm = QPushButton(T.SC_REMOVE)
        row.addWidget(add)
        row.addWidget(rm)
        row.addStretch(1)
        lay.addLayout(row)
        note = QLabel(T.SC_NOTE)
        note.setWordWrap(True)
        note.setObjectName("CardMeta")
        lay.addWidget(note)
        buttons = _save_cancel()
        lay.addWidget(buttons)
        add.clicked.connect(lambda: add_row({"time": "09:00", "action": "start_group"}))
        rm.clicked.connect(lambda: table.removeRow(table.currentRow()) if table.currentRow() >= 0 else None)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        rules = []
        folded = [d.strip().casefold() for d in day_names]
        for r in range(table.rowCount()):
            act = table.cellWidget(r, 3).currentData()
            rule = {"time": table.cellWidget(r, 1).time().toString("HH:mm"), "action": act}
            days = [folded.index(d.strip().casefold()) for d in table.cellWidget(r, 2).text().split(",")
                    if d.strip().casefold() in folded]
            if days:
                rule["days"] = sorted(set(days))
            tgt = table.cellWidget(r, 4)
            if tgt.isEnabled() and tgt.currentData():
                rule["target"] = tgt.currentData()
            elif act not in ("sleep", "shutdown"):
                continue  # hedefsiz başlat/durdur kuralı anlamsız
            if not table.cellWidget(r, 0).isChecked():
                rule["enabled"] = False
            rules.append(rule)
        self._save_settings_patch({"schedules": rules})

    # ================================================================== #
    # 🔗 Kart paylaşımı
    # ================================================================== #
    def share_item(self, item_id: str) -> None:
        raw = self.ctx.config.raw_item(item_id)
        if raw is None:
            return
        try:
            url = share.encode(raw)
        except LauncherError as err:
            show_error(self, T.SH_TITLE, err)
            return
        self._show_share_dialog(url, T.SH_INTRO.format(n=raw.get("name", item_id)))

    def _show_share_dialog(self, url: str, intro: str) -> None:
        from .mw_remote import qr_pixmap

        dlg = QDialog(self)
        dlg.setWindowTitle(T.SH_TITLE)
        dlg.resize(460, 600)
        lay = QVBoxLayout(dlg)
        head = QLabel(intro)
        head.setWordWrap(True)
        head.setObjectName("WizardText")
        lay.addWidget(head)
        pic = QLabel()
        pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        try:
            pic.setPixmap(qr_pixmap(url, scale=5 if len(url) < 600 else 3))
        except ValueError:
            pic.setText(T.SH_TOO_BIG_QR)
        lay.addWidget(pic, 1)
        link = QLineEdit(url)
        link.setReadOnly(True)
        lay.addWidget(link)
        buttons = QDialogButtonBox()
        copy = buttons.addButton(T.SH_COPY, QDialogButtonBox.ButtonRole.ActionRole)
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(url),
                                      self.statusBar().showMessage(T.SH_COPIED, 3000)))
        buttons.addButton(T.DLG_CLOSE, QDialogButtonBox.ButtonRole.RejectRole).clicked.connect(dlg.reject)
        lay.addWidget(buttons)
        dlg.exec()

    def import_shared_item(self) -> None:
        clip = QApplication.clipboard().text().strip()
        text, ok = QInputDialog.getText(self, T.SH_IMPORT_TITLE, T.SH_IMPORT_TEXT,
                                        text=clip if "c=" in clip else "")
        if not ok or not text.strip():
            return
        try:
            group, items = share.decode_any(text)
        except LauncherError as err:
            show_error(self, T.SH_IMPORT_TITLE, err)
            return
        raw = items[0]
        lines = "".join(f"<li><b>{_esc(it.get('name', '?'))} · {os_name}</b>: <code>{_esc(desc)}</code></li>"
                        for it in items for os_name, desc in share.describe(it))
        box = QMessageBox(self)
        box.setWindowTitle(T.SH_IMPORT_TITLE)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.RichText)
        title = T.SH_GROUP_NAME.format(g=_esc(group.get("name", "?")), n=len(items)) if group else _esc(raw.get("name", "?"))
        box.setText(T.SH_CONFIRM.format(n=title, l=lines))
        add = box.addButton(T.SH_ADD, QMessageBox.ButtonRole.AcceptRole)
        box.addButton(T.DLG_CANCEL, QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not add:
            return
        if group is not None:
            self._config_write(lambda: self.ctx.config.add_group_bundle(group, items))
            self.statusBar().showMessage(T.SH_ADDED.format(n=group.get("name", "")), 5000)
            return
        raw["id"] = self.ctx.config.unique_id(raw.get("id") or "kart")
        self._config_write(lambda: self.ctx.config.add_items([raw]))
        self.statusBar().showMessage(T.SH_ADDED.format(n=raw.get("name", "")), 5000)

    # ================================================================== #
    # 🎁 Yıllık özet
    # ================================================================== #
    def _wrapped(self, year: str, games_only: bool) -> wrapped.Wrapped:
        seconds, runs, days = self.ctx.history.year(year)
        names = {i.id: i.name for i in self.ctx.items}
        only = {i.id for i in self.ctx.items if gamemode.is_game(i)} if games_only else None
        return wrapped.build(year, seconds, runs, days, names, only)

    def show_wrapped(self) -> None:
        years = self.ctx.history.years() or [str(datetime.now().year)]
        dlg = QDialog(self)
        dlg.setWindowTitle(T.YW_TITLE)
        dlg.resize(560, 820)
        lay = QVBoxLayout(dlg)
        top = QHBoxLayout()
        year_box = QComboBox()
        year_box.addItems(years)
        games = QCheckBox(T.YW_GAMES_ONLY)
        games.setChecked(True)
        top.addWidget(year_box)
        top.addWidget(games)
        top.addStretch(1)
        lay.addLayout(top)
        pic = QLabel()
        pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(pic, 1)
        buttons = QDialogButtonBox()
        save = buttons.addButton(T.YW_SAVE, QDialogButtonBox.ButtonRole.ActionRole)
        copy = buttons.addButton(T.YW_COPY, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(T.DLG_CLOSE, QDialogButtonBox.ButtonRole.RejectRole).clicked.connect(dlg.reject)
        lay.addWidget(buttons)
        state: dict = {}

        def refresh() -> None:
            img = render_wrapped(self._wrapped(year_box.currentText(), games.isChecked()))
            state["img"] = img
            pic.setPixmap(QPixmap.fromImage(img).scaledToHeight(min(700, dlg.height() - 120),
                                                                Qt.TransformationMode.SmoothTransformation))

        def do_save() -> None:
            path, _f = QFileDialog.getSaveFileName(dlg, T.YW_SAVE, str(Path.home() / f"custom-launcher-{year_box.currentText()}.png"),
                                                   "PNG (*.png)")
            if path:
                state["img"].save(path, "PNG")
                self.statusBar().showMessage(T.YW_SAVED.format(p=path), 5000)

        year_box.currentIndexChanged.connect(lambda _i: refresh())
        games.toggled.connect(lambda _c: refresh())
        save.clicked.connect(do_save)
        copy.clicked.connect(lambda: QApplication.clipboard().setImage(state["img"]))
        refresh()
        dlg.exec()

    # ================================================================== #
    # 🖼 Kapaktan arka plan
    # ================================================================== #
    def _background_source(self) -> Path | None:
        for item_id in self.ctx.history.recent(30):
            item = self.ctx.items_by_id.get(item_id)
            if item is None or not item.icon:
                continue
            p = Path(item.icon)
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".bmp") and p.is_file():
                return p
        return None

    def _apply_background(self) -> None:
        content = self.findChild(QObject, "ContentArea")
        if content is None:
            return
        src = self._background_source() if self.ctx.settings.background == "cover" else None
        if src is None:
            content.setStyleSheet("")
            return
        dark = self.palette().window().color().lightness() < 128
        out = self.ctx.data_dir / "background.png"
        try:
            make_backdrop(QImage(str(src)), dark).save(str(out), "PNG")
        except Exception:  # noqa: BLE001 — bozuk resim arka planı engellemesin
            content.setStyleSheet("")
            return
        content.setStyleSheet(f"#ContentArea {{ border-image: url('{out.as_posix()}') 0 0 0 0 stretch stretch; }}")

    # ================================================================== #
    # ⌨ Komut paleti: komutlar + her yerden açan kısayol (Windows)
    # ================================================================== #
    def palette_commands(self) -> list[tuple[str, object]]:
        cmds = [
            (T.SET_MENU, self.open_settings_dialog), (T.RM_MENU, self.show_remote), (T.GM_MENU, self.show_game_mode),
            (T.SC_MENU, self.show_scheduler), (T.YW_MENU, self.show_wrapped), (T.ST_MENU, self.show_stats),
            (T.WN_MENU, self.show_whatsnew), (T.SH_IMPORT, self.import_shared_item), (T.ADD_NEW, self.new_item),
            (T.ADD_SCAN_GAMES, lambda: self.scan_items("games")), (T.BIG_OPEN, self.open_bigscreen),
            (T.RELOAD_TIP.split("(")[0].strip(), self.reload_config), (T.HELP_MENU, self.show_help),
        ]
        if hasattr(self, "toggle_overlay"):
            cmds += [(T.OV_MENU, self.toggle_overlay), (T.CL_CMD, self.save_clip), (T.SS_MENU, self.show_stream),
                     (T.SY_MENU, self.show_sync), (T.CO_ADD, lambda: self.edit_collection(None)),
                     (T.OV_SHOT, self.take_screenshot)]
        if hasattr(self, "reboot_to_other_os") and self.power_btn.isVisible():
            cmds.append((self.power_btn.toolTip(), self.reboot_to_other_os))
        return cmds

    def _apply_hotkey(self) -> None:
        from .hotkey import GlobalHotkey

        want = self.ctx.settings.quick_hotkey if self.ctx.os_name == "windows" else ""
        if self._hotkey is not None and self._hotkey.spec == want:
            return
        if self._hotkey is not None:
            self._hotkey.unregister()
            self._hotkey = None
        if want:
            hk = GlobalHotkey(want, self.open_quick)
            if hk.register():
                self._hotkey = hk
            else:
                self._log_system(T.HK_FAILED.format(k=want))

    def _shutdown_play(self) -> None:
        if self._hotkey is not None:
            self._hotkey.unregister()
        if self._gm.on:  # kapanırken kapatılan uygulamaları geri aç, güç planını geri al
            for key in list(self._gm.active):
                self._gm.leave(key)

    # ================================================================== #
    # 📱 Telefondan bilgisayar kontrolü (sunucu thread'inden çağrılır)
    # ================================================================== #
    def _remote_pc(self, action: str) -> str | None:
        if not self.ctx.settings.remote_pc:
            return "disabled"

        def work() -> None:
            ok = pcctl.perform(action, self.ctx.os_name)
            self._play_sig.pc_done.emit(action, ok)

        threading.Thread(target=work, daemon=True, name="remote-pc").start()
        return None

    def _on_pc_done(self, action: str, ok: bool) -> None:
        label = getattr(T, f"PC_A_{action.upper()}", action)
        self._log_system(T.PC_LOG.format(a=label, r=T.PC_OK if ok else T.PC_FAIL))
        if action == "shutdown" and ok:
            self.notify(T.RM_TITLE, T.PC_SHUTDOWN_NOTE.format(s=pcctl.SHUTDOWN_DELAY_S))

    def _remote_screen(self) -> bytes | None:
        if not self.ctx.settings.remote_screen:
            return None
        with self._screen_lock:
            self._screen_event.clear()
            self._screen_bytes = None
            self._play_sig.screen_request.emit()
            self._screen_event.wait(5)
            return self._screen_bytes

    def _grab_screen(self) -> None:
        try:
            screen = QApplication.primaryScreen()
            pix = screen.grabWindow(0) if screen is not None else QPixmap()
            if not pix.isNull():
                if pix.width() > 1600:
                    pix = pix.scaledToWidth(1600, Qt.TransformationMode.SmoothTransformation)
                data = QByteArray()
                buf = QBuffer(data)
                buf.open(QIODevice.OpenModeFlag.WriteOnly)
                pix.save(buf, "JPG", 70)
                self._screen_bytes = bytes(data.data())
        finally:
            self._screen_event.set()


def _save_cancel() -> QDialogButtonBox:
    buttons = QDialogButtonBox()
    save = QPushButton(T.ED_SAVE)
    save.setObjectName("Primary")
    buttons.addButton(save, QDialogButtonBox.ButtonRole.AcceptRole)
    buttons.addButton(QPushButton(T.DLG_CANCEL), QDialogButtonBox.ButtonRole.RejectRole)
    return buttons


def _esc(text: str) -> str:
    import html

    return html.escape(str(text))


# --------------------------------------------------------------------------- #
# Çizim yardımcıları
# --------------------------------------------------------------------------- #
def make_backdrop(src: QImage, dark: bool, width: int = 1600) -> QImage:
    """Kapaktan bulanık ve karartılmış (açık temada ağartılmış) arka plan."""
    if src.isNull():
        raise ValueError("empty image")
    small = src.scaled(48, 48 * max(1, src.height()) // max(1, src.width()) or 27,
                       Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    small = small.scaled(24, max(8, small.height() // 2), Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    big = small.scaled(width, width * 9 // 16, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_RGB32)
    p = QPainter(big)
    p.fillRect(big.rect(), QColor(11, 13, 18, 200) if dark else QColor(244, 245, 249, 205))
    p.end()
    return big


def _fmt_hours(seconds: float) -> str:
    h = seconds / 3600
    return f"{h:.0f}" if h >= 10 else f"{h:.1f}".rstrip("0").rstrip(".") if h >= 0.1 else "0"


def render_wrapped(w: wrapped.Wrapped, width: int = 1080, height: int = 1350) -> QImage:
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    g = QLinearGradient(0, 0, width, height)
    g.setColorAt(0, QColor("#1e1036"))
    g.setColorAt(0.55, QColor("#4c1d95"))
    g.setColorAt(1, QColor("#0e7490"))
    p.fillRect(img.rect(), g)
    m = 80

    def text(x, y, s, size, weight=QFont.Weight.Normal, color="#ffffff", w_=width - 2 * m, align=Qt.AlignmentFlag.AlignLeft):
        f = QFont()
        f.setPixelSize(size)
        f.setWeight(weight)
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(QRectF(x, y, w_, size * 1.5), int(align | Qt.AlignmentFlag.AlignVCenter), s)

    text(m, 70, "Custom Launcher", 34, QFont.Weight.DemiBold, "#c4b5fd")
    text(m, 118, T.YW_HEAD.format(y=w.year), 64, QFont.Weight.Black)
    # büyük sayı
    text(m, 250, _fmt_hours(w.total_s), 190, QFont.Weight.Black)
    text(m, 520, T.YW_HOURS, 42, QFont.Weight.DemiBold, "#e9d5ff")
    stats = [(str(w.sessions), T.YW_SESSIONS), (str(w.days), T.YW_DAYS), (str(w.longest_streak), T.YW_STREAK)]
    col = (width - 2 * m) / 3
    for i, (num, label) in enumerate(stats):
        text(m + i * col, 610, num, 64, QFont.Weight.Bold, w_=col)
        text(m + i * col, 700, label, 26, QFont.Weight.Normal, "#ddd6fe", w_=col)
    text(m, 790, T.YW_TOP, 34, QFont.Weight.DemiBold, "#c4b5fd")
    top = w.top or []
    peak = max((s for _n, s, _r in top), default=1) or 1
    y = 850
    for rank, (name, secs, _runs) in enumerate(top, 1):
        bar_w = (width - 2 * m) * max(0.08, secs / peak)
        path = QPainterPath()
        path.addRoundedRect(QRectF(m, y, bar_w, 72), 18, 18)
        p.fillPath(path, QColor(255, 255, 255, 46 if rank > 1 else 80))
        text(m + 24, y + 6, f"{rank}. {name}", 32, QFont.Weight.DemiBold, w_=width - 2 * m - 220)
        text(width - m - 220, y + 6, T.YW_H.format(h=_fmt_hours(secs)), 30, QFont.Weight.Bold, w_=196,
             align=Qt.AlignmentFlag.AlignRight)
        y += 88
    if not top:
        text(m, 860, T.YW_EMPTY, 32, QFont.Weight.Normal, "#ddd6fe")
    month = T.YW_MONTHS.split(",")[int(w.busiest_month) - 1] if w.busiest_month else "-"
    text(m, height - 120, T.YW_FOOT.format(m=month, g=w.games_played), 28, QFont.Weight.Normal, "#e9d5ff")
    p.end()
    return img
