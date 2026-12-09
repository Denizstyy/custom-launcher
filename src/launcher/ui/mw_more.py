"""v1.16 (mixin): oyun içi panel, klip kaydı, kontrolcü profilleri, mağaza rozetleri (güncelleme / HLTB /
başarımlar), telefonda oyna (Sunshine), bulut senkronu, akıllı koleksiyonlar, ana sayfa paneli,
grup paylaşımı.

MainWindow'a karıştırılır; self, MainWindow örneğidir.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
)

from .. import strings as T
from ..core import clips, gamemode, pcctl, share, smartlists, storeinfo, sunshine, sync
from ..core.config import atomic_write_json
from ..core.covers import steam_appid_of
from ..core.errors import LauncherError
from ..core.models import CATEGORIES, Status, category_label
from ..i18n import get_language
from .dialogs import show_error

OVERLAY_HOTKEY_ID = 0x4C44
CLIP_HOTKEY_ID = 0x4C45
SYNC_INTERVAL_MS = 60_000


class _MoreSignals(QObject):
    info = Signal(str, object)           # öğe, {"update": …, "hltb": …, "ach": …}
    remote_group = Signal(str, str)      # grup, start|stop (kumanda thread'inden)
    remote_stream = Signal()


class MoreMixin:
    def _setup_more(self) -> None:
        self._more_sig = _MoreSignals(self)
        self._more_sig.info.connect(self._on_store_info)
        self._more_sig.remote_group.connect(self._on_remote_group)
        self._more_sig.remote_stream.connect(self._start_stream)
        self._overlay = None
        self._clipper = clips.ClipRecorder(self.ctx.os_name)
        self._pads = clips.ControllerProfiles(self.ctx.os_name)
        self._store_cache = storeinfo.InfoCache(self.ctx.data_dir / "storeinfo.json")
        self._store_info: dict[str, dict] = {}
        self._game_started: dict[str, float] = {}
        self._more_hotkeys: list = []
        self.collection_ids: set[str] | None = None
        self._collection_name = ""
        self.bridge.status.connect(self._more_on_status)
        self.bridge.finished.connect(self._more_on_finished)
        self._build_collections_sidebar()
        self._build_dashboard()
        self._sync_timer = QTimer(self)
        self._sync_timer.timeout.connect(self._sync_now)
        self._sync_timer.start(SYNC_INTERVAL_MS)
        self._dash_timer = QTimer(self)
        self._dash_timer.timeout.connect(self._refresh_dashboard)
        self._dash_timer.start(60_000)
        self._apply_more_settings()
        QTimer.singleShot(4000, self._refresh_store_info)
        QTimer.singleShot(3000, self._sync_now)

    def _apply_more_settings(self) -> None:
        self._apply_more_hotkeys()
        self._refresh_collections()
        self._refresh_dashboard()

    # ================================================================== #
    # Oyun başlayınca / kapanınca: klip arabelleği, kontrolcü profili, panel
    # ================================================================== #
    def _running_games(self) -> list[str]:
        return [i for i in self._game_started if self.ctx.runner.is_running(i)]

    def _more_on_status(self, item_id: str, status_value: str, _message: str) -> None:
        if status_value != Status.RUNNING.value or item_id in self._game_started:
            return
        item = self.ctx.items_by_id.get(item_id)
        if item is None or not gamemode.is_game(item):
            return
        self._game_started[item_id] = time.time()
        if self.ctx.settings.clips and self._clipper.start():
            self.log_panel.append(item_id, "info", T.CL_BUFFER_ON.format(s=clips.REPLAY_SECONDS))
        if item.controller_profile:
            err = self._pads.activate(item_id, item.controller_profile)
            msg = T.CP_ON.format(p=Path(item.controller_profile).name) if err is None else \
                T.CP_FAIL.format(e={"missing": T.CP_MISSING, "no_antimicrox": T.CP_NO_AMX}.get(err, err))
            self.log_panel.append(item_id, "info" if err is None else "error", msg)
        self._update_overlay_game()

    def _more_on_finished(self, item_id: str, _code, _runtime: float) -> None:
        if self._game_started.pop(item_id, None) is None:
            return
        self._pads.deactivate(item_id)
        if not self._running_games():
            self._clipper.stop()
        self._update_overlay_game()
        self._refresh_dashboard()
        QTimer.singleShot(5000, self._refresh_store_info)  # oyun kapanınca güncelleme durumu değişmiş olabilir

    # ================================================================== #
    # 🕹 Oyun içi panel
    # ================================================================== #
    def toggle_overlay(self) -> None:
        if self._overlay is None:
            from .overlay import GameOverlay

            self._overlay = GameOverlay()
            self._overlay.action.connect(self._on_overlay_action)
        self._update_overlay_game()
        self._overlay.toggle()

    def _update_overlay_game(self) -> None:
        if self._overlay is None:
            return
        games = self._running_games()
        if games:
            last = max(games, key=lambda i: self._game_started[i])
            self._overlay.set_game(self.ctx.items_by_id[last].name, self._game_started[last])
        else:
            self._overlay.set_game(None, None)

    def _on_overlay_action(self, action: str) -> None:
        if action == "clip":
            self.save_clip()
        elif action == "screenshot":
            self.take_screenshot()
        elif action == "palette":
            self._overlay.hide()
            self.open_quick()
        elif action == "launcher":
            self.show_from_tray()
        elif action == "stop_game":
            games = self._running_games()
            if games:
                self.ctx.runner.stop(max(games, key=lambda i: self._game_started[i]))
        else:
            threading.Thread(target=pcctl.perform, args=(action, self.ctx.os_name), daemon=True).start()

    def save_clip(self) -> None:
        if not self._clipper.available:
            self.notify(T.CL_TITLE, T.CL_UNAVAILABLE)
            return
        if self.ctx.os_name == "linux" and self._clipper.proc is None:
            self.notify(T.CL_TITLE, T.CL_NOT_RECORDING)
            return
        ok = self._clipper.save()
        self.notify(T.CL_TITLE, T.CL_SAVED.format(p=clips.clips_dir()) if ok and self.ctx.os_name != "windows"
                    else T.CL_SENT if ok else T.CL_FAILED)

    def take_screenshot(self) -> None:
        def grab() -> None:
            screen = QApplication.primaryScreen()
            if screen is None:
                return
            folder = Path.home() / "Pictures" / "Custom Launcher"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / datetime.now().strftime("%Y%m%d-%H%M%S.png")
            if screen.grabWindow(0).save(str(path), "PNG"):
                self.notify(T.OV_SHOT, T.OV_SHOT_SAVED.format(p=path))
            if self._overlay is not None:
                self._overlay.show()

        if self._overlay is not None and self._overlay.isVisible():
            self._overlay.hide()  # paneli fotoğrafa katma
            QTimer.singleShot(250, grab)
        else:
            grab()

    def _apply_more_hotkeys(self) -> None:
        from .hotkey import GlobalHotkey

        for hk in self._more_hotkeys:
            hk.unregister()
        self._more_hotkeys = []
        if self.ctx.os_name != "windows":
            return
        st = self.ctx.settings
        for spec, cb, hid in ((st.overlay_hotkey, self.toggle_overlay, OVERLAY_HOTKEY_ID),
                              (st.clip_hotkey, self.save_clip, CLIP_HOTKEY_ID)):
            if spec:
                hk = GlobalHotkey(spec, cb, hid)
                if hk.register():
                    self._more_hotkeys.append(hk)
                else:
                    self._log_system(T.HK_FAILED.format(k=spec))

    def _shutdown_more(self) -> None:
        for hk in self._more_hotkeys:
            hk.unregister()
        self._clipper.stop()
        self._pads.deactivate(self._pads.owner)

    # ================================================================== #
    # 🎮 Kontrolcü profili
    # ================================================================== #
    def pick_controller_profile(self, item_id: str) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle(T.CP_TITLE)
        box.setText(T.CP_TEXT.format(n=item.name, p=item.controller_profile or T.CP_NONE))
        pick = box.addButton(T.CP_PICK, QMessageBox.ButtonRole.AcceptRole)
        clear = box.addButton(T.CP_CLEAR, QMessageBox.ButtonRole.DestructiveRole) if item.controller_profile else None
        box.addButton(T.DLG_CANCEL, QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is pick:
            path, _f = QFileDialog.getOpenFileName(self, T.CP_TITLE, str(Path.home()), "AntiMicroX (*.amgp);;* (*)")
            if not path:
                return
            value = path
        elif clear is not None and box.clickedButton() is clear:
            value = ""
        else:
            return

        def edit(raw: dict) -> None:
            if value:
                raw["controller_profile"] = value
            else:
                raw.pop("controller_profile", None)

        self._config_write(lambda: self.ctx.config.bulk_update({item_id}, edit, "edit"))

    # ================================================================== #
    # ⬆ ⏱ 🏆 Mağaza bilgisi rozetleri
    # ================================================================== #
    def _refresh_store_info(self) -> None:
        st = self.ctx.settings
        steam: dict[str, str] = {}
        games = []
        for item in self.ctx.items:
            if not gamemode.is_game(item):
                continue
            games.append((item.id, item.name))
            for prof in item.profiles.values():
                appid = steam_appid_of(prof.target)
                if appid:
                    steam[item.id] = appid
                    break
        os_name, drives = self.ctx.os_name, self.ctx.settings.drives
        want_hltb, key, sid = st.hltb, st.steam_api_key, st.steam_id

        def work() -> None:
            libs = storeinfo.steam_libraries(os_name, drives)
            states = storeinfo.steam_update_states(set(steam.values()), libs)
            for item_id, name in games:
                info = {"update": states.get(steam.get(item_id, ""))}
                if want_hltb:
                    info["hltb"] = storeinfo.hltb_cached(self._store_cache, name)
                if key and sid and item_id in steam:
                    info["ach"] = storeinfo.achievements_cached(self._store_cache, steam[item_id], key, sid)
                self._more_sig.info.emit(item_id, info)

        threading.Thread(target=work, daemon=True, name="storeinfo").start()

    def _on_store_info(self, item_id: str, info: dict) -> None:
        self._store_info[item_id] = info
        card = self.cards.get(item_id)
        if card is not None:
            played = self.play_info(item_id).seconds / 3600 if hasattr(self, "play_info") else None
            card.set_info(info.get("update"), info.get("hltb"), info.get("ach"), played)
        self._refresh_dashboard()

    def reapply_store_info(self) -> None:
        """Kartlar yeniden oluşturulunca rozetleri geri koy."""
        for item_id, info in self._store_info.items():
            card = self.cards.get(item_id)
            if card is not None:
                played = self.play_info(item_id).seconds / 3600 if hasattr(self, "play_info") else None
                card.set_info(info.get("update"), info.get("hltb"), info.get("ach"), played)

    # ================================================================== #
    # 📺 Telefonda oyna (Sunshine + Moonlight)
    # ================================================================== #
    def _start_stream(self) -> str | None:
        cmd = sunshine.find_sunshine(self.ctx.os_name)
        if cmd is None:
            return "no_sunshine"
        if not sunshine.is_running():
            if not sunshine.start(cmd):
                return "start_failed"
            self._log_system(T.SS_STARTED)
        return None

    def _remote_stream(self) -> str | None:
        """Kumanda thread'inden: Sunshine kurulu mu bak, açmayı GUI thread'ine bırak."""
        if sunshine.find_sunshine(self.ctx.os_name) is None:
            return "no_sunshine"
        self._more_sig.remote_stream.emit()
        return None

    def show_stream(self) -> None:
        cmd = sunshine.find_sunshine(self.ctx.os_name)
        running = sunshine.is_running()
        dlg = QDialog(self)
        dlg.setWindowTitle(T.SS_TITLE)
        dlg.resize(540, 460)
        lay = QVBoxLayout(dlg)
        text = QLabel()
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        if cmd is None:
            text.setText(T.SS_MISSING.format(u=sunshine.SUNSHINE_DL))
        else:
            text.setText(T.SS_STEPS.format(state=T.SS_ON if running else T.SS_OFF, w=sunshine.WEB_UI,
                                           a=sunshine.MOONLIGHT_ANDROID, i=sunshine.MOONLIGHT_IOS))
        lay.addWidget(text, 1)
        buttons = QDialogButtonBox()
        if cmd is not None:
            start = buttons.addButton(T.SS_START, QDialogButtonBox.ButtonRole.ActionRole)
            start.setEnabled(not running)

            def do_start() -> None:
                err = self._start_stream()
                if err:
                    show_error(dlg, T.SS_TITLE, LauncherError(T.SS_FAILED))
                else:
                    start.setEnabled(False)

            start.clicked.connect(do_start)
            web = buttons.addButton(T.SS_WEB, QDialogButtonBox.ButtonRole.ActionRole)
            web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(sunshine.WEB_UI)))
        else:
            dl = buttons.addButton(T.SS_DOWNLOAD, QDialogButtonBox.ButtonRole.ActionRole)
            dl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(sunshine.SUNSHINE_DL)))
        buttons.addButton(T.DLG_CLOSE, QDialogButtonBox.ButtonRole.RejectRole).clicked.connect(dlg.reject)
        lay.addWidget(buttons)
        dlg.exec()

    # ================================================================== #
    # 📱 Kumanda: gruplar
    # ================================================================== #
    def snapshot_remote_groups(self) -> None:
        """GUI thread'inde: kumanda sunucusunun okuyacağı grup listesi."""
        running = set(self.ctx.runner.running_ids())
        self._remote_group_snapshot = [{"id": g.id, "name": g.name, "icon": g.icon or "▶", "count": len(g.items),
                                        "running": any(i in running for i in g.items)} for g in self.ctx.groups]

    def _remote_groups(self) -> list[dict]:
        return getattr(self, "_remote_group_snapshot", [])

    def _remote_group_action(self, group_id: str, verb: str) -> str | None:
        self._more_sig.remote_group.emit(group_id, verb)
        return None

    def _on_remote_group(self, group_id: str, verb: str) -> None:
        self._log_system(T.RM_GROUP_LOG.format(g=group_id, a=T.GRP_START if verb == "start" else T.GRP_STOP))
        (self.launch_group if verb == "start" else self.stop_group)(group_id)

    # ================================================================== #
    # 🔗 Grup paylaşımı
    # ================================================================== #
    def share_group(self, group_id: str) -> None:
        raw = self.ctx.config.raw_group(group_id)
        if raw is None:
            return
        ids = list(dict.fromkeys(list(raw.get("items") or []) + list(raw.get("stop") or [])))
        items = [r for i in ids if (r := self.ctx.config.raw_item(i)) is not None]
        try:
            url = share.encode_group(raw, items)
        except LauncherError as err:
            show_error(self, T.SH_TITLE, err)
            return
        self._show_share_dialog(url, T.SH_GROUP_INTRO.format(n=raw.get("name", group_id), c=len(items)))

    # ================================================================== #
    # ☁ Bulut senkronu
    # ================================================================== #
    def _sync_dir(self) -> Path | None:
        from ..core.saves import resolve_mirror

        return resolve_mirror(self.ctx.settings.sync_dir, self.ctx.resolver)

    def _sync_state_path(self) -> Path:
        return self.ctx.data_dir / "sync_state.json"

    def _sync_now(self, force_push: bool = False) -> None:
        folder = self._sync_dir()
        if folder is None:
            return
        apps = self.ctx.config.raw_apps()
        if apps is None:
            return
        settings_raw = self.ctx.config.raw_settings()
        try:
            last = json.loads(self._sync_state_path().read_text(encoding="utf-8")).get("hash", "")
        except (OSError, ValueError, AttributeError):
            last = ""
        remote_state = sync.read_remote(folder)
        decision = "push" if force_push else sync.decide(remote_state, apps, settings_raw, last)
        try:
            if decision == "push":
                digest = sync.push(folder, apps, settings_raw)
            elif decision == "pull":
                self.ctx.config.replace_apps(remote_state.apps)
                self.ctx.config.write_settings(sync.merged_settings(settings_raw, remote_state))
                digest = remote_state.hash
                self._log_system(T.SY_PULLED.format(d=remote_state.device))
                self.notify(T.SY_TITLE, T.SY_PULLED.format(d=remote_state.device))
                self.reload_config()
            else:
                digest = remote_state.hash if remote_state else last
            atomic_write_json(self._sync_state_path(), {"hash": digest, "time": time.time()})
        except (OSError, LauncherError) as exc:
            self._log_system(T.SY_FAILED.format(e=exc))

    def show_sync(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(T.SY_TITLE)
        dlg.resize(560, 300)
        lay = QVBoxLayout(dlg)
        intro = QLabel(T.SY_INTRO)
        intro.setWordWrap(True)
        intro.setObjectName("WizardText")
        lay.addWidget(intro)
        row = QHBoxLayout()
        path = QLineEdit(self.ctx.settings.sync_dir)
        path.setPlaceholderText(T.SY_HINT)
        browse = QPushButton("…")
        browse.setFixedWidth(36)
        row.addWidget(path, 1)
        row.addWidget(browse)
        lay.addLayout(row)
        remote_state = sync.read_remote(self._sync_dir()) if self._sync_dir() else None
        status = QLabel(T.SY_LAST.format(d=remote_state.device, t=datetime.fromtimestamp(remote_state.time)
                                         .strftime("%d.%m.%Y %H:%M")) if remote_state else T.SY_EMPTY)
        status.setObjectName("CardMeta")
        lay.addWidget(status)
        lay.addStretch(1)
        buttons = QDialogButtonBox()
        save = QPushButton(T.ED_SAVE)
        save.setObjectName("Primary")
        buttons.addButton(save, QDialogButtonBox.ButtonRole.AcceptRole)
        now = buttons.addButton(T.SY_NOW, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(QPushButton(T.DLG_CANCEL), QDialogButtonBox.ButtonRole.RejectRole)
        lay.addWidget(buttons)
        browse.clicked.connect(lambda: (p := QFileDialog.getExistingDirectory(dlg, T.SY_TITLE, path.text() or str(Path.home())))
                               and path.setText(p))
        now.clicked.connect(lambda: (self._save_settings_patch({"sync_dir": path.text().strip()}), self._sync_now(),
                                     dlg.accept()))
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        if dlg.exec() == QDialog.DialogCode.Accepted and path.text().strip() != self.ctx.settings.sync_dir:
            self._save_settings_patch({"sync_dir": path.text().strip()})
            self._sync_now()

    # ================================================================== #
    # 🗂 Akıllı koleksiyonlar
    # ================================================================== #
    def _build_collections_sidebar(self) -> None:
        sb = self.tag_list.parentWidget().layout()
        idx = sb.indexOf(self.tag_list) - 1   # "Etiketler" başlığının önüne
        row = QHBoxLayout()
        title = QLabel(T.CO_TITLE)
        title.setObjectName("SidebarTitle")
        add = QToolButton()
        add.setText("＋")
        add.setObjectName("Ghost")
        add.setToolTip(T.CO_ADD)
        add.clicked.connect(lambda: self.edit_collection(None))
        row.addWidget(title)
        row.addStretch(1)
        row.addWidget(add)
        sb.insertLayout(idx, row)
        self.coll_list = QListWidget()
        self.coll_list.setMaximumHeight(170)
        self.coll_list.itemClicked.connect(self._on_collection)
        self.coll_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.coll_list.customContextMenuRequested.connect(self._collection_menu)
        sb.insertWidget(idx + 1, self.coll_list)

    def _collections(self) -> list[smartlists.Collection]:
        return smartlists.builtin(get_language()) + smartlists.from_settings(self.ctx.settings.collections)

    def _collection_info(self) -> dict:
        out = {}
        for item in self.ctx.items:
            p = self.play_info(item.id) if hasattr(self, "play_info") else None
            out[item.id] = (p.last_played if p else self.ctx.history.get(item.id).last_run_dt,
                            (p.seconds if p else self.ctx.history.get(item.id).total_runtime_s) / 3600)
        return out

    def _refresh_collections(self) -> None:
        if not hasattr(self, "coll_list"):
            return
        info = self._collection_info()
        current = self._collection_name
        self.coll_list.clear()
        for c in self._collections():
            hits = smartlists.evaluate(self.ctx.items, c.rule, info)
            n = len(hits)
            if c.name == current:
                self.collection_ids = set(hits)  # öğeler değişince seçili koleksiyon da güncellensin
            li = QListWidgetItem(f"{c.icon}  {c.name}  ({n})")
            li.setData(Qt.ItemDataRole.UserRole, c)
            self.coll_list.addItem(li)
            if c.name == current:
                li.setSelected(True)

    def _on_collection(self, li: QListWidgetItem) -> None:
        c: smartlists.Collection = li.data(Qt.ItemDataRole.UserRole)
        if self._collection_name == c.name:  # ikinci tık: kapat
            self.clear_collection()
            return
        self._collection_name = c.name
        self.collection_ids = set(smartlists.evaluate(self.ctx.items, c.rule, self._collection_info()))
        self._apply_filters()

    def clear_collection(self) -> None:
        self._collection_name = ""
        self.collection_ids = None
        if hasattr(self, "coll_list"):
            self.coll_list.clearSelection()
        self._apply_filters()

    def _collection_menu(self, pos) -> None:
        li = self.coll_list.itemAt(pos)
        if li is None:
            return
        c: smartlists.Collection = li.data(Qt.ItemDataRole.UserRole)
        if c.builtin:
            return
        from PySide6.QtWidgets import QMenu

        menu = QMenu(self)
        menu.addAction(T.MENU_EDIT, lambda: self.edit_collection(c.id))
        menu.addAction(T.MENU_DELETE, lambda: self._save_settings_patch(
            {"collections": [x for x in self.ctx.settings.collections if str(x.get("id")) != c.id]}))
        menu.exec(self.coll_list.mapToGlobal(pos))

    def edit_collection(self, coll_id: str | None) -> None:
        existing = next((x for x in self.ctx.settings.collections if str(x.get("id")) == coll_id), None) or {}
        rule = dict(existing.get("rule") or {})
        dlg = QDialog(self)
        dlg.setWindowTitle(T.CO_EDIT)
        dlg.resize(460, 480)
        lay = QVBoxLayout(dlg)
        form = QFormLayout()
        name = QLineEdit(existing.get("name", ""))
        icon = QLineEdit(existing.get("icon", "🗂"))
        cat = QComboBox()
        cat.addItem(T.CO_ANY, "")
        for c in CATEGORIES:
            cat.addItem(category_label(c), c)
        cat.setCurrentIndex(max(0, cat.findData(rule.get("category", ""))))
        tags_all = QLineEdit(", ".join(rule.get("tags_all") or []))
        tags_any = QLineEdit(", ".join(rule.get("tags_any") or []))
        fav = QCheckBox(T.CO_FAV)
        fav.setChecked(bool(rule.get("favorite")))
        vr = QCheckBox(T.CO_VR)
        vr.setChecked(bool(rule.get("vr")))
        never = QCheckBox(T.CO_NEVER)
        never.setChecked(bool(rule.get("never_played")))

        def spin(value, suffix: str) -> QSpinBox:
            s = QSpinBox()
            s.setRange(0, 3650)
            s.setSpecialValueText("—")
            s.setSuffix(suffix)
            s.setValue(int(value or 0))
            return s

        within = spin(rule.get("played_within"), T.CO_DAYS)
        notfor = spin(rule.get("not_played_for"), T.CO_DAYS)
        hours = QDoubleSpinBox()
        hours.setRange(0, 10000)
        hours.setSpecialValueText("—")
        hours.setSuffix(T.CO_HOURS)
        hours.setValue(float(rule.get("min_hours") or 0))
        top = spin(rule.get("top"), "")
        form.addRow(T.ED_NAME, name)
        form.addRow(T.ED_ICON, icon)
        form.addRow(T.CO_CATEGORY, cat)
        form.addRow(T.CO_TAGS_ALL, tags_all)
        form.addRow(T.CO_TAGS_ANY, tags_any)
        form.addRow("", fav)
        form.addRow("", vr)
        form.addRow("", never)
        form.addRow(T.CO_WITHIN, within)
        form.addRow(T.CO_NOTFOR, notfor)
        form.addRow(T.CO_MINH, hours)
        form.addRow(T.CO_TOP, top)
        lay.addLayout(form)
        buttons = QDialogButtonBox()
        save = QPushButton(T.ED_SAVE)
        save.setObjectName("Primary")
        buttons.addButton(save, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QPushButton(T.DLG_CANCEL), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec() != QDialog.DialogCode.Accepted or not name.text().strip():
            return
        split = lambda w: [t.strip().lstrip("#") for t in w.text().split(",") if t.strip()]  # noqa: E731
        new_rule = {k: v for k, v in {
            "category": cat.currentData() or None, "tags_all": split(tags_all) or None, "tags_any": split(tags_any) or None,
            "favorite": fav.isChecked() or None, "vr": vr.isChecked() or None, "never_played": never.isChecked() or None,
            "played_within": within.value() or None, "not_played_for": notfor.value() or None,
            "min_hours": hours.value() or None, "top": top.value() or None}.items() if v is not None}
        entry = {"id": coll_id or f"c{int(time.time())}", "name": name.text().strip(), "icon": icon.text().strip() or "🗂",
                 "rule": new_rule}
        others = [x for x in self.ctx.settings.collections if str(x.get("id")) != coll_id]
        self._save_settings_patch({"collections": others + [entry]})

    # ================================================================== #
    # 🏠 Ana sayfa paneli
    # ================================================================== #
    def _build_dashboard(self) -> None:
        parent_lay = self.group_band.parentWidget().layout()
        self.dash = QFrame()
        self.dash.setObjectName("HomeDash")
        h = QHBoxLayout(self.dash)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(14)
        self.dash_cover = QLabel()
        self.dash_cover.setObjectName("DashCover")
        self.dash_cover.setFixedSize(54, 72)
        self.dash_cover.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.dash_cover)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.dash_kicker = QLabel(T.DB_CONTINUE)
        self.dash_kicker.setObjectName("DashSub")
        self.dash_title = QLabel()
        self.dash_title.setObjectName("DashTitle")
        self.dash_sub = QLabel()
        self.dash_sub.setObjectName("DashSub")
        col.addWidget(self.dash_kicker)
        col.addWidget(self.dash_title)
        col.addWidget(self.dash_sub)
        h.addLayout(col, 1)
        self.dash_play = QPushButton(T.BTN_START)
        self.dash_play.setObjectName("Primary")
        self.dash_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dash_play.clicked.connect(lambda: self._dash_item and self.activate_item(self._dash_item))
        h.addWidget(self.dash_play)
        self.dash_week = QLabel()
        self.dash_week.setObjectName("DashSub")
        self.dash_week.setMinimumWidth(170)
        h.addWidget(self.dash_week)
        self.dash_extra = QLabel()
        self.dash_extra.setObjectName("DashSub")
        self.dash_extra.setWordWrap(True)
        self.dash_extra.setMinimumWidth(170)
        h.addWidget(self.dash_extra)
        self._dash_item: str | None = None
        parent_lay.insertWidget(parent_lay.indexOf(self.group_band), self.dash)

    def _next_rule(self) -> str | None:
        now = datetime.now()
        best = None
        for r in self.ctx.settings.schedules:
            if r.get("enabled") is False or not r.get("time"):
                continue
            hh, mm = (int(x) for x in r["time"].split(":"))
            for add in range(8):
                day = now.toordinal() + add
                d = datetime.fromordinal(day).replace(hour=hh, minute=mm)
                if d <= now or (r.get("days") and d.weekday() not in r["days"]):
                    continue
                if best is None or d < best[0]:
                    best = (d, r)
                break
        if best is None:
            return None
        d, r = best
        label = getattr(T, f"SC_A_{r['action'].upper()}", r["action"])
        target = self._rule_target_name(r["action"], r.get("target", "")) if hasattr(self, "_rule_target_name") else ""
        when = d.strftime("%H:%M") if d.date() == now.date() else d.strftime("%a %H:%M")
        return f"⏰ {when} · {label} {target}".strip()

    def _refresh_dashboard(self) -> None:
        if not hasattr(self, "dash"):
            return
        st = self.ctx.settings
        searching = bool(self.search.text().strip()) if hasattr(self, "search") else False
        recent = [i for i in self.ctx.history.recent(10) if i in self.ctx.items_by_id and self._supported(self.ctx.items_by_id[i])]
        if not st.home_dashboard or searching or not recent:
            self.dash.hide()
            return
        item = self.ctx.items_by_id[recent[0]]
        self._dash_item = item.id
        running = self.ctx.runner.is_running(item.id)
        self.dash_title.setText(item.name)
        p = self.play_info(item.id) if hasattr(self, "play_info") else None
        hours = (p.seconds if p else 0) / 3600
        last = (p.last_played if p else None) or self.ctx.history.get(item.id).last_run_dt
        self.dash_sub.setText(T.DB_SUB.format(h=f"{hours:.1f}", w=last.strftime("%d.%m %H:%M") if last else "-"))
        self.dash_play.setText(T.BTN_STOP if running else T.BTN_START)
        self.dash_play.setEnabled(not running)
        from .icons import item_pixmap

        pix = item_pixmap(item.icon, self._resolve_target(item), 72, self.ctx.os_name)
        if pix is not None:
            self.dash_cover.setPixmap(pix.scaled(54, 72, Qt.AspectRatioMode.KeepAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))
        else:
            self.dash_cover.setText(item.icon if item.icon and len(item.icon) <= 3 else "🎮")
        days = self.ctx.history.daily(7)
        totals = [sum(v.values()) / 3600 for _d, v in days]
        peak = max(totals) or 1
        bars = "".join("▁▂▃▄▅▆▇█"[min(7, int(t / peak * 7.99))] if t else "·" for t in totals)
        self.dash_week.setText(T.DB_WEEK.format(b=bars, h=f"{sum(totals):.1f}"))
        extra = []
        nxt = self._next_rule()
        if nxt:
            extra.append(nxt)
        updates = sum(1 for i in self._store_info.values() if i.get("update") == "update")
        if updates:
            extra.append(T.DB_UPDATES.format(n=updates))
        self.dash_extra.setText("\n".join(extra))
        self.dash_extra.setVisible(bool(extra))
        self.dash.show()
