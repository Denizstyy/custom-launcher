"""Ana pencere: arama/filtre, kart ızgarası, son kullanılanlar, log paneli ve durum çubuğu."""

from __future__ import annotations

import hashlib
import html
import shutil
import time
import logging
import os
import unicodedata
from pathlib import Path

from PySide6.QtCore import QEvent, QFileSystemWatcher, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import strings as T
from ..i18n import LANGUAGE_NAMES, LANGUAGES, get_language
from ..context import AppContext
from ..core.errors import LauncherError
from ..core.models import CATEGORIES, CATEGORY_ICONS, OS_ICONS, OS_LABELS, Status, category_label
from ..core.platform import mount_command, open_path
from ..core.runner import SYSTEM_LOG_ID
from .bridge import RunnerBridge
from .card import AppCard
from .dialogs import PlanDialog, confirm_dangerous, show_error, show_messages
from .flow_layout import FlowLayout
from .log_panel import LogPanel
from ..core.bootswitch import (
    explain_windows_result,
)
from .extras import ExtrasMixin
from .mw_groups import GroupsMixin
from .mw_items import ItemsMixin
from .mw_monitor import MonitorMixin
from .mw_settings import SettingsMixin
from .mw_shell import ShellMixin
from .extras2 import V16Mixin
from .mw_vr import VRMixin
from .mw_remote import RemoteMixin
from .mw_playtime import PlaytimeMixin
from .mw_play import PlayMixin
from .mw_more import MoreMixin
from .mw_v18 import V18Mixin
from ..core import system
from ..core.monitor import UsageSampler
from ..core.textutil import fuzzy_score
from .quick import QuickLauncher
from .update import UpdateController

log = logging.getLogger("launcher.ui")


class _UiSignals(QObject):
    health = Signal(str, bool, str)   # öğe, sağlıklı mı, açıklama

_STATUS_HINTS = {  # strings modülündeki anahtarlar (aktif dilde çözülür)
    Status.MISSING: "HINT_MISSING",
    Status.UNMOUNTED: "HINT_UNMOUNTED",
    Status.NO_PROFILE: "HINT_NO_PROFILE",
    Status.ERROR: "HINT_ERROR",
}


def fold(text: str) -> str:
    """Türkçe/aksan duyarsız arama için metni sadeleştirir (ı/İ/ç/ş… → i/c/s…)."""
    text = text.replace("İ", "i").replace("I", "i").replace("ı", "i")
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


class MainWindow(ItemsMixin, SettingsMixin, ShellMixin, MonitorMixin, GroupsMixin,
                 V18Mixin, V16Mixin, VRMixin, RemoteMixin, PlaytimeMixin, PlayMixin, MoreMixin, ExtrasMixin, QMainWindow):
    def __init__(self, root: Path, dry_run: bool = False, app_dir: Path | None = None):
        super().__init__()
        self.bridge = RunnerBridge()
        self.ctx = AppContext(root, self.bridge.callbacks(), app_dir=app_dir)
        AppCard.os_name = self.ctx.os_name
        AppCard.resolve_target = self._resolve_target
        self._selected: set[str] = set()
        self._focus_id: str | None = None
        self._visible_order: list[str] = []
        self._cols = 1
        self._scores: dict[str, int] = {}
        self._group_queue: list[str] = []
        self.cards: dict[str, AppCard] = {}
        self.dry_run = dry_run or self.ctx.settings.dry_run
        self.category_filter: str | None = None
        self.tag_filter: set[str] = set()
        self._config_hash = self._hash_config()
        self._open_boxes: list[QMessageBox] = []

        self.setWindowTitle(f"{T.WINDOW_TITLE} — {OS_LABELS[self.ctx.os_name]}")
        self.resize(1320, 860)
        self._build_ui()
        self._connect()
        self._populate()
        self._show_report(self.ctx.last_report, initial=True)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self._refresh_statuses)
        self.refresh_timer.start(int(self.ctx.settings.status_refresh_seconds * 1000))

        # Canlı kaynak kullanımı ve sunucu sağlık kontrolleri
        self._sampler = UsageSampler()
        self._health: dict[str, dict] = {}
        self._restarts: dict[str, int] = {}
        self._pending_restart: set[str] = set()
        self._ui_signals = _UiSignals()
        self._ui_signals.health.connect(self._on_health_result)
        self.monitor_timer = QTimer(self)
        self.monitor_timer.timeout.connect(self._monitor_tick)
        self.monitor_timer.start(2000)
        QTimer.singleShot(1500, self._autostart)
        self._setup_extras()
        self._setup_v16()
        self._setup_vr()
        self._setup_remote()
        self._setup_playtime()
        self._refresh_saved_filters()
        self.log_panel.command_entered.connect(self.send_console)
        self.log_panel.filter_changed.connect(self._update_console)
        if not self.ctx.settings.setup_done:
            QTimer.singleShot(1800, self.open_setup_wizard)
        QTimer.singleShot(2200, self._maybe_show_whatsnew)
        if self.ctx.settings.check_updates:
            QTimer.singleShot(9000, self._check_announcement)

        self._quitting = False
        self._relayout_timer = QTimer(self)
        self._relayout_timer.setSingleShot(True)
        self._relayout_timer.setInterval(60)
        self._relayout_timer.timeout.connect(self._apply_filters)
        self.quick = QuickLauncher(self)
        self.quick.launch.connect(self.activate_item)
        self.quick.launch_group.connect(self.launch_group)
        self.tray: QSystemTrayIcon | None = None
        self._setup_tray()
        self._setup_dualboot()
        self._setup_v18()
        self._setup_play()
        self._setup_more()

        self.updates = UpdateController(self, self.update_btn, self.ctx.app_dir, self.ctx.data_dir,
                                        auto_check=self.ctx.settings.check_updates,
                                        auto_install=self.ctx.settings.auto_update)

        self.watcher = QFileSystemWatcher(self)
        self._watch_config()
        self.reload_debounce = QTimer(self)
        self.reload_debounce.setSingleShot(True)
        self.reload_debounce.setInterval(400)
        self.reload_debounce.timeout.connect(self._on_config_changed)
        self.watcher.fileChanged.connect(lambda _p: self.reload_debounce.start())
        self.watcher.directoryChanged.connect(lambda _p: self.reload_debounce.start())

        self._log_system(T.MSG_STARTED.format(o=OS_LABELS[self.ctx.os_name]))

    # ================================================================== #
    # Arayüz kurulumu
    # ================================================================== #
    def _build_ui(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # --- Üst çubuk ---
        header = QFrame()
        header.setObjectName("Header")
        h = QHBoxLayout(header)
        h.setContentsMargins(16, 10, 16, 10)
        h.setSpacing(8)
        logo = QLabel()
        logo_path = self.ctx.app_dir / "assets" / "icons" / "app.svg"
        if logo_path.exists():
            logo.setPixmap(QIcon(str(logo_path)).pixmap(34, 34))
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title = QLabel(T.WINDOW_TITLE)
        title.setObjectName("AppTitle")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("AppSubtitle")
        title_box.addWidget(title)
        title_box.addWidget(self.subtitle)
        self.os_badge = QLabel(f"{OS_ICONS.get(self.ctx.os_name, '•')} {OS_LABELS[self.ctx.os_name]}")
        self.os_badge.setObjectName("OsBadge")
        self.os_badge.setToolTip(T.OS_PROFILE_TIP)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T.SEARCH_PLACEHOLDER)
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(180)
        self.search.setMaximumWidth(420)
        search_icon = self.ctx.app_dir / "assets" / "icons" / "search.svg"
        if search_icon.exists():
            self.search.addAction(QIcon(str(search_icon)), QLineEdit.ActionPosition.LeadingPosition)
        # Ekle menüsü: elle, kurulu programlardan, oyun kütüphanelerinden, grup
        self.add_btn = QToolButton()
        self.add_btn.setText("＋")
        self.add_btn.setObjectName("AddButton")
        self.add_btn.setToolTip(T.ADD_TIP)
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        add_menu = QMenu(self.add_btn)
        add_menu.addAction(T.ADD_NEW, self.new_item)
        add_menu.addAction(T.TPL_ADD, self.add_from_template)
        add_menu.addAction(T.SH_IMPORT, self.import_shared_item)
        add_menu.addAction(T.ADD_SCAN_ALL, lambda: self.scan_items("all"))
        add_menu.addSeparator()
        add_menu.addAction(T.ADD_SCAN_PROGRAMS, lambda: self.scan_items("programs"))
        add_menu.addAction(T.ADD_SCAN_GAMES, lambda: self.scan_items("games"))
        add_menu.addSeparator()
        add_menu.addAction(T.ADD_GROUP, lambda: self.edit_group(None))
        add_menu.addSeparator()
        add_menu.addAction(T.BIG_OPEN, lambda: self.open_bigscreen())
        add_menu.addAction(T.PLUGINS_OPEN, lambda: self.open_plugins_folder())
        self.add_btn.setMenu(add_menu)
        self.fav_btn = QToolButton()
        self.fav_btn.setText(T.FAVORITES_ONLY)
        self.fav_btn.setCheckable(True)
        # Aktif OS için profili olmayan kartlar (ör. Linux'ta yalnızca-Windows programları)
        self.hidden_btn = QToolButton()
        self.hidden_btn.setCheckable(True)
        self.hidden_btn.setChecked(not self.ctx.settings.hide_unsupported)
        self.dry_cb = QCheckBox(T.DRY_RUN)
        self.dry_cb.setToolTip(T.DRY_RUN_TIP)
        self.dry_cb.setChecked(self.dry_run)
        self.reload_btn = QPushButton(T.RELOAD)
        self.reload_btn.setToolTip(T.RELOAD_TIP)
        # Görünüm menüsü: ızgara/kompakt/liste, sıralama, tema (anında uygulanır, settings.json'a kaydedilir)
        self.view_btn = QToolButton()
        self.view_btn.setText("▦")
        self.view_btn.setToolTip(T.VIEW_TIP)
        self.view_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.view_menu = QMenu(self.view_btn)
        self.view_menu.aboutToShow.connect(self._fill_view_menu)
        self.view_btn.setMenu(self.view_menu)

        # Yapılandırma menüsü: apps.json / settings.json / yapılandırma klasörü
        self.cfg_btn = QToolButton()
        self.cfg_btn.setText("⚙")
        self.cfg_btn.setToolTip(T.CONFIG_MENU_TIP)
        self.cfg_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        cfg_menu = QMenu(self.cfg_btn)
        cfg_menu.addAction(T.SET_MENU, self.open_settings_dialog)
        cfg_menu.addAction(T.WIZ_MENU, self.open_setup_wizard)
        cfg_menu.addSeparator()
        cfg_menu.addAction(T.OPEN_CONFIG_ACTION, lambda: self._open_config(None))
        cfg_menu.addAction(T.OPEN_SETTINGS_ACTION, self._open_settings)
        cfg_menu.addSeparator()
        cfg_menu.addAction(T.OPEN_CONFIG_DIR, lambda: self._safe_open(str(self.ctx.config.config_dir)))
        cfg_menu.addSeparator()
        cfg_menu.addAction(T.RM_MENU, self.show_remote)
        cfg_menu.addAction(T.WK_MENU, self.show_wake_help)
        cfg_menu.addAction(T.WN_MENU, self.show_whatsnew)
        cfg_menu.addAction(T.ST_MENU, self.show_stats)
        cfg_menu.addAction(T.YW_MENU, self.show_wrapped)
        cfg_menu.addAction(T.SC_MENU, self.show_scheduler)
        cfg_menu.addAction(T.GM_MENU, self.show_game_mode)
        cfg_menu.addAction(T.OV_MENU, self.toggle_overlay)
        cfg_menu.addAction(T.SS_MENU, self.show_stream)
        cfg_menu.addAction(T.SY_MENU, self.show_sync)
        cfg_menu.addSeparator()
        cfg_menu.addAction(T.BK_MENU, self.show_backups)
        cfg_menu.addAction(T.BK_EXPORT, self.export_config)
        cfg_menu.addAction(T.BK_IMPORT, self.import_config)
        cfg_menu.addAction(T.BK_MOVE, self.move_config_location)
        cfg_menu.addSeparator()
        cfg_menu.addAction(T.FS_MENU, self.disable_fast_startup)
        cfg_menu.addAction(T.CLOCK_MENU, self.fix_clock)
        cfg_menu.addAction(T.HELP_MENU, self.show_help)
        self.cfg_btn.setMenu(cfg_menu)
        self.log_toggle = QToolButton()
        self.log_toggle.setText(T.LOG_TOGGLE)
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(True)
        # Dil seçici: seçim settings.json'a yazılır ve launcher yeniden başlatılır
        self.lang_btn = QToolButton()
        self.lang_btn.setText(f"🌐 {get_language().upper()}")
        self.lang_btn.setToolTip(T.LANG_TIP)
        self.lang_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        lang_menu = QMenu(self.lang_btn)
        for code in LANGUAGES:
            act = lang_menu.addAction(LANGUAGE_NAMES[code])
            act.setCheckable(True)
            act.setChecked(code == get_language())
            act.triggered.connect(lambda _c=False, c=code: self._change_language(c))
        self.lang_btn.setMenu(lang_menu)
        self.update_btn = QToolButton()
        other = "windows" if self.ctx.os_name == "linux" else "linux"
        self.power_btn = QToolButton()
        self.power_btn.setText("⏻")
        self.power_btn.setObjectName("PowerButton")
        self.power_btn.setToolTip(T.BOOT_TIP.format(o=OS_LABELS[other]))
        self.power_btn.clicked.connect(self.reboot_to_other_os)
        h.addWidget(logo)
        h.addLayout(title_box)
        h.addSpacing(10)
        h.addWidget(self.os_badge)
        h.addStretch(1)
        h.addWidget(self.search)
        h.addWidget(self.add_btn)
        h.addWidget(self.fav_btn)
        h.addWidget(self.hidden_btn)
        h.addSpacing(8)
        h.addWidget(self.dry_cb)
        h.addWidget(self.reload_btn)
        h.addWidget(self.view_btn)
        h.addWidget(self.cfg_btn)
        h.addWidget(self.log_toggle)
        h.addWidget(self.lang_btn)
        h.addWidget(self.update_btn)
        h.addWidget(self.power_btn)
        self.vr_btn = self._build_vr_button()
        h.insertWidget(h.indexOf(self.power_btn), self.vr_btn)
        self.bell_btn = self._build_bell()
        h.insertWidget(h.indexOf(self.lang_btn), self.bell_btn)
        outer.addWidget(header)

        # --- Dry-run ve hata şeritleri ---
        self.dry_banner = QLabel(T.DRY_RUN_BANNER)
        self.dry_banner.setObjectName("DryRunBanner")
        self.dry_banner.setVisible(self.dry_run)
        outer.addWidget(self.dry_banner)

        self.alert_bar = QFrame()
        self.alert_bar.setObjectName("AlertBar")
        ab = QHBoxLayout(self.alert_bar)
        ab.setContentsMargins(14, 6, 14, 6)
        self.alert_label = QLabel()
        self.alert_label.setWordWrap(True)
        self.alert_btn = QPushButton(T.ALERT_DETAILS)
        ab.addWidget(self.alert_label, 1)
        ab.addWidget(self.alert_btn)
        self.alert_bar.hide()
        outer.addWidget(self.alert_bar)

        # --- Gövde: kenar çubuğu + kartlar / log ---
        body = QSplitter(Qt.Orientation.Horizontal)
        body.setChildrenCollapsible(False)

        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setMinimumWidth(190)
        sidebar.setMaximumWidth(260)
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(10, 4, 10, 10)
        sb.setSpacing(2)
        lbl = QLabel(T.CATEGORIES_TITLE)
        lbl.setObjectName("SidebarTitle")
        sb.addWidget(lbl)
        self.cat_list = QListWidget()
        self.cat_list.setFixedHeight(7 * 34)
        sb.addWidget(self.cat_list)
        # Kayıtlı filtreler (#7)
        frow = QHBoxLayout()
        self.filter_title = QLabel(T.FILTERS_TITLE)
        self.filter_title.setObjectName("SidebarTitle")
        save_filter = QToolButton()
        save_filter.setText("＋")
        save_filter.setToolTip(T.FILTER_SAVE)
        save_filter.setObjectName("Ghost")
        save_filter.clicked.connect(self.save_current_filter)
        frow.addWidget(self.filter_title)
        frow.addStretch(1)
        frow.addWidget(save_filter)
        sb.addLayout(frow)
        self.filter_list = QListWidget()
        self.filter_list.itemClicked.connect(self.apply_saved_filter)
        self.filter_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.filter_list.customContextMenuRequested.connect(self._saved_filter_menu)
        self.filter_list.hide()
        sb.addWidget(self.filter_list)
        lbl2 = QLabel(T.TAGS_TITLE)
        lbl2.setObjectName("SidebarTitle")
        sb.addWidget(lbl2)
        self.tag_list = QListWidget()
        sb.addWidget(self.tag_list, 1)
        body.addWidget(sidebar)

        right = QSplitter(Qt.Orientation.Vertical)
        right.setChildrenCollapsible(False)
        content = QWidget()
        content.setObjectName("ContentArea")
        cl = QVBoxLayout(content)
        cl.setContentsMargins(22, 16, 12, 0)
        cl.setSpacing(12)

        section = QHBoxLayout()
        section.setSpacing(10)
        self.section_title = QLabel(T.ALL)
        self.section_title.setObjectName("SectionTitle")
        self.section_count = QLabel()
        self.section_count.setObjectName("SectionCount")
        section.addWidget(self.section_title)
        section.addWidget(self.section_count)
        section.addStretch(1)
        cl.addLayout(section)

        self.group_band = QWidget()
        self.group_band.setObjectName("RecentBand")
        self.group_layout = QHBoxLayout(self.group_band)
        self.group_layout.setContentsMargins(0, 0, 0, 0)
        self.group_layout.setSpacing(6)
        cl.addWidget(self.group_band)

        self.selection_bar = self._build_selection_bar()
        cl.addWidget(self.selection_bar)

        self.recent_band = QWidget()
        self.recent_band.setObjectName("RecentBand")
        self.recent_layout = QHBoxLayout(self.recent_band)
        self.recent_layout.setContentsMargins(0, 0, 0, 0)
        self.recent_layout.setSpacing(6)
        cl.addWidget(self.recent_band)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.card_area = QWidget()
        self.card_area.setObjectName("CardArea")
        self.flow = FlowLayout(self.card_area)
        self.flow.setContentsMargins(0, 4, 8, 16)
        self.scroll.setWidget(self.card_area)
        cl.addWidget(self.scroll, 1)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("EmptyLabel")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        cl.addWidget(self.empty_label)
        right.addWidget(content)

        self.log_panel = LogPanel(self.ctx.settings.log_max_lines)
        right.addWidget(self.log_panel)
        right.setStretchFactor(0, 4)
        right.setStretchFactor(1, 1)
        right.setSizes([680, 170])
        body.addWidget(right)
        body.setStretchFactor(1, 1)
        outer.addWidget(body, 1)
        self.setCentralWidget(central)

        # --- Durum çubuğu: sürücüler ---
        self.drive_labels: list[QLabel] = []

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        QShortcut(QKeySequence("F5"), self, activated=self.reload_config)
        QShortcut(QKeySequence("Escape"), self, activated=self.search.clear)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.log_toggle.toggle)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_quick)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=self.new_item)
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo_last)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.open_settings_dialog)
        QShortcut(QKeySequence("F1"), self, activated=self.show_help)
        # Ok tuşları kaydırma alanına ve aramaya gitmeden önce kart gezintisine yönlendirilir
        self.scroll.installEventFilter(self)
        self.search.installEventFilter(self)

    def _connect(self) -> None:
        self.search.textChanged.connect(self._apply_filters)
        self.fav_btn.toggled.connect(self._apply_filters)
        self.hidden_btn.toggled.connect(lambda _: (self._rebuild_sidebar(), self._apply_filters()))
        self.dry_cb.toggled.connect(self._set_dry_run)
        self.reload_btn.clicked.connect(self.reload_config)
        self.log_toggle.toggled.connect(self.log_panel.setVisible)
        self.alert_btn.clicked.connect(self._show_report_details)
        self.cat_list.currentItemChanged.connect(self._on_category)
        self.tag_list.itemChanged.connect(self._on_tag)
        self.log_panel.open_log_file.connect(
            lambda: self._safe_open(str(self.ctx.data_dir / "launcher.log")))
        self.log_panel.open_log_dir.connect(lambda: self._safe_open(str(self.ctx.data_dir)))

        self.bridge.output.connect(self.log_panel.append)
        self.bridge.status.connect(self._on_status)
        self.bridge.error.connect(self._on_error)
        self.bridge.finished.connect(lambda *_: self._refresh_recent())
        self.bridge.finished.connect(self._on_finished_extras)
        self.bridge.utility_done.connect(self._on_utility_done)

    # ================================================================== #
    # Doldurma ve filtreleme
    # ================================================================== #
    def _populate(self) -> None:
        items = self.ctx.items
        ids = {i.id for i in items}
        for removed in set(self.cards) - ids:
            card = self.cards.pop(removed)
            card.setParent(None)
            card.deleteLater()
        for item in items:
            card = self.cards.get(item.id)
            if card is None:
                card = AppCard(item)
                card.setParent(self.card_area)
                card.start_requested.connect(self.request_start)
                card.stop_requested.connect(self.request_stop)
                card.mount_requested.connect(self.request_mount)
                card.log_requested.connect(self.show_log)
                card.config_requested.connect(self._open_config)
                card.favorite_toggled.connect(self.toggle_favorite)
                card.preview_requested.connect(lambda i: self.request_start(i, force_preview=True))
                card.open_folder_requested.connect(self.open_target_folder)
                card.edit_requested.connect(self.edit_item)
                card.duplicate_requested.connect(self.duplicate_item)
                card.delete_requested.connect(self.delete_item)
                card.drop_requested.connect(self.move_item)
                card.select_toggled.connect(self.toggle_select)
                card.activated.connect(self.activate_item)
                card.focus_requested.connect(self.focus_item_window)
                card.cover_requested.connect(self.fetch_cover)
                card.saves_backup_requested.connect(self.backup_item_saves)
                card.share_requested.connect(self.share_item)
                card.perf_requested.connect(self.show_item_perf)
                card.controller_requested.connect(self.pick_controller_profile)
                card.saves_restore_requested.connect(self.restore_item_saves)
                self.cards[item.id] = card
            else:
                card.set_item(item)
            card.set_dry_run(self.dry_run)
            card.set_running(self.ctx.runner.is_running(item.id))
            card.set_stats(self.ctx.history.get(item.id), self.play_info(item.id))

        self._rebuild_sidebar()
        self.log_panel.set_items({i.id: i.name for i in items})
        self._rebuild_drive_labels()
        self._refresh_statuses()
        self._refresh_recent()
        self._refresh_groups()
        self._apply_filters()
        if hasattr(self, "_v16"):
            self._refresh_saved_filters()
            QTimer.singleShot(500, self._load_protondb)
        if hasattr(self, "_more_sig"):
            self.reapply_store_info()
            self._refresh_collections()

    def _supported(self, item) -> bool:
        return item.profile_for(self.ctx.os_name) is not None

    def _pool(self) -> list:
        """Gizleme ayarına göre listelenebilecek öğeler."""
        if self.hidden_btn.isChecked():
            return list(self.ctx.items)
        return [i for i in self.ctx.items if self._supported(i)]

    def _rebuild_sidebar(self) -> None:
        pool = self._pool()
        counts = {c: 0 for c in CATEGORIES}
        for item in pool:
            counts[item.category] = counts.get(item.category, 0) + 1
        self.cat_list.blockSignals(True)
        self.cat_list.clear()
        all_item = QListWidgetItem(f"✦  {T.ALL}  ({len(pool)})")
        all_item.setData(Qt.ItemDataRole.UserRole, None)
        self.cat_list.addItem(all_item)
        selected = all_item
        for cat in CATEGORIES:
            li = QListWidgetItem(f"{CATEGORY_ICONS[cat]}  {category_label(cat)}  ({counts[cat]})")
            li.setData(Qt.ItemDataRole.UserRole, cat)
            self.cat_list.addItem(li)
            if cat == self.category_filter:
                selected = li
        self.cat_list.setCurrentItem(selected)
        self.cat_list.blockSignals(False)

        tags = sorted({t for i in pool for t in i.tags}, key=fold)
        self.tag_filter &= set(tags)
        self.tag_list.blockSignals(True)
        self.tag_list.clear()
        for tag in tags:
            n = sum(1 for i in pool if tag in i.tags)
            li = QListWidgetItem(f"#{tag}  ({n})")
            li.setData(Qt.ItemDataRole.UserRole, tag)
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(Qt.CheckState.Checked if tag in self.tag_filter else Qt.CheckState.Unchecked)
            self.tag_list.addItem(li)
        self.tag_list.blockSignals(False)

    def _on_category(self, current: QListWidgetItem | None, _prev=None) -> None:
        self.category_filter = current.data(Qt.ItemDataRole.UserRole) if current else None
        self._apply_filters()

    def _on_tag(self, li: QListWidgetItem) -> None:
        tag = li.data(Qt.ItemDataRole.UserRole)
        if li.checkState() == Qt.CheckState.Checked:
            self.tag_filter.add(tag)
        else:
            self.tag_filter.discard(tag)
        self._apply_filters()

    def _matches(self, item, words: list[str]) -> bool:
        if not self.hidden_btn.isChecked() and not self._supported(item):
            return False
        if self.fav_btn.isChecked() and not item.favorite:
            return False
        if getattr(self, "vr_only", False) and not item.is_vr:
            return False
        if self.category_filter and item.category != self.category_filter:
            return False
        if self.tag_filter and not self.tag_filter.intersection(item.tags):
            return False
        if getattr(self, "collection_ids", None) is not None and item.id not in self.collection_ids:
            return False
        if words:
            score = fuzzy_score(self.search.text(), item.name,
                                " ".join([item.description, item.category, category_label(item.category), item.id, *item.tags]))
            self._scores[item.id] = score or 0
            return score is not None
        return True

    def _apply_filters(self) -> None:
        words = fold(self.search.text()).split()
        sort = self.ctx.settings.sort
        if sort == "manual":
            ordered = list(self.ctx.items)  # apps.json sırası (sürükle-bırakla değişir)
        elif sort == "name":
            ordered = sorted(self.ctx.items, key=lambda i: fold(i.name))
        elif sort == "usage":
            ordered = sorted(self.ctx.items, key=lambda i: (-self.ctx.history.get(i.id).count, fold(i.name)))
        elif sort == "playtime":
            ordered = sorted(self.ctx.items, key=lambda i: (-self.play_info(i.id).seconds, fold(i.name)))
        elif sort in ("recent", "forgotten"):
            def last(i):
                dt = self.play_info(i.id).last_played
                return dt.timestamp() if dt else None
            played = [i for i in self.ctx.items if last(i) is not None]
            never = sorted((i for i in self.ctx.items if last(i) is None), key=lambda i: fold(i.name))
            played.sort(key=last, reverse=(sort == "recent"))
            ordered = played + never
        else:
            ordered = sorted(self.ctx.items, key=lambda i: (not i.favorite, fold(i.name)))
        AppCard.drag_enabled = sort == "manual" and not words
        view = self.ctx.settings.view
        avail = max(self.scroll.viewport().width() - 10, 300)
        list_width = max(avail - 4, 600)
        # Duyarlı genişlik: sütun sayısını sığdır, kalan boşluğu kartlara paylaştır (#1)
        spacing = 14
        scale = max(0.7, min(self.ctx.settings.card_scale, 1.6))
        min_w, max_w = (int(220 * scale), int(300 * scale)) if view == "compact" else (int(300 * scale), int(400 * scale))
        self._cols = 1 if view == "list" else max(1, (avail + spacing) // (min_w + spacing))
        card_width = min(max_w, (avail - (self._cols - 1) * spacing) // self._cols)
        self._scores: dict[str, int] = {}
        shown = [item for item in ordered if self._matches(item, words)]
        if words:  # aramada en iyi eşleşme önde (bulanık arama, #8)
            shown.sort(key=lambda i: -self._scores.get(i.id, 0))
        shown_ids = {i.id for i in shown}
        self.flow.clear_items()
        for item in ordered:
            if item.id not in shown_ids:
                self.cards[item.id].setVisible(False)
        for item in shown:
            card = self.cards[item.id]
            card.setVisible(True)
            card.set_view(view, list_width, card_width)
            card.set_selected(item.id in self._selected)
            self.flow.addWidget(card)
        visible = len(shown)
        self._visible_order = [i.id for i in shown]
        if self._focus_id not in shown_ids:
            self._focus_id = None
        self._update_selection_bar()
        self.flow.invalidate()
        self.card_area.updateGeometry()
        if self.fav_btn.isChecked():
            title = T.FAVORITES_TITLE
        elif self.category_filter:
            title = f"{CATEGORY_ICONS[self.category_filter]}  {category_label(self.category_filter)}"
        else:
            title = T.ALL
        if self.tag_filter:
            title += "  ·  " + ", ".join(f"#{t}" for t in sorted(self.tag_filter, key=fold))
        if getattr(self, "_collection_name", ""):
            title += f"  ·  🗂 {self._collection_name}"
        self.section_title.setText(title)
        suffix = f'  ·  "{self.search.text()}"' if words else ""
        if getattr(self, "vr_only", False):
            suffix += "  ·  🥽 VR"
        self.section_count.setText(T.ITEMS_COUNT.format(n=visible) + suffix)
        self._update_subtitle()
        n_hidden = sum(1 for i in self.ctx.items if not self._supported(i))
        self.hidden_btn.setVisible(n_hidden > 0)
        self.hidden_btn.setText((T.HIDDEN_BTN_SHOWN if self.hidden_btn.isChecked() else T.HIDDEN_BTN).format(n=n_hidden))
        self.hidden_btn.setToolTip(T.HIDDEN_TIP.format(n=n_hidden))
        if not self.ctx.items:
            self.empty_label.setText(T.NO_ITEMS)
        else:
            self.empty_label.setText(T.NO_RESULTS)
        self.empty_label.setVisible(visible == 0)
        self.scroll.setVisible(visible > 0)
        if hasattr(self, "_refresh_dashboard"):
            self._refresh_dashboard()

    def _update_subtitle(self) -> None:
        self.subtitle.setText(T.SUBTITLE.format(
            n=len(self.ctx.items),
            f=sum(1 for i in self.ctx.items if i.favorite),
            r=len(self.ctx.runner.running_ids()),
        ))

    def _on_finished_extras(self, item_id: str, _rc, _runtime: float) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item and item.saves and item.backup_saves_on_exit:
            self.backup_item_saves(item_id, quiet=True)

    def _resolve_target(self, item) -> str | None:
        """Kart ikonları için öğenin aktif OS'teki hedef dosya yolu (çözülemezse None)."""
        profile = item.profile_for(self.ctx.os_name)
        if profile is None or profile.type not in ("executable", "script"):
            return None
        try:
            target = self.ctx.resolver.expand_path(profile.target)
        except LauncherError:
            return None
        return target if os.path.isabs(target) else shutil.which(profile.target)

    # ================================================================== #
    # Son kullanılanlar
    # ================================================================== #

    def _refresh_recent(self) -> None:
        while self.recent_layout.count():
            w = self.recent_layout.takeAt(0).widget()
            if w:
                w.deleteLater()
        ids = [i for i in self.ctx.history.recent(self.ctx.settings.recent_limit) if i in self.ctx.items_by_id]
        self.recent_band.setVisible(bool(ids))
        if not ids:
            return
        lbl = QLabel(T.RECENT)
        lbl.setObjectName("RecentLabel")
        self.recent_layout.addWidget(lbl)
        for item_id in ids:
            item = self.ctx.items_by_id[item_id]
            btn = QPushButton(f"{item.icon or CATEGORY_ICONS.get(item.category, '')} {item.name}")
            btn.setObjectName("RecentChip")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            stats = self.ctx.history.get(item_id)
            btn.setToolTip(T.RECENT_TIP.format(n=stats.count))
            btn.clicked.connect(lambda _=False, i=item_id: self.request_start(i))
            self.recent_layout.addWidget(btn)
        self.recent_layout.addStretch(1)
        for item_id, card in self.cards.items():
            card.set_stats(self.ctx.history.get(item_id), self.play_info(item_id))

    # ================================================================== #
    # Durumlar ve sürücüler
    # ================================================================== #
    def _refresh_statuses(self) -> None:
        for item in self.ctx.items:
            card = self.cards.get(item.id)
            if card and not self.ctx.runner.is_running(item.id):
                card.set_check(self.ctx.check(item))
        self._update_drive_labels()
        if hasattr(self, "disk_label"):
            self._update_disk_label()

    def _rebuild_drive_labels(self) -> None:
        for lbl in self.drive_labels:
            self.statusBar().removeWidget(lbl)
            lbl.deleteLater()
        self.drive_labels = []
        for _ in self.ctx.settings.drives:
            lbl = QLabel()
            self.statusBar().addPermanentWidget(lbl)
            self.drive_labels.append(lbl)
        self._update_drive_labels()

    def _update_drive_labels(self) -> None:
        for lbl, ds in zip(self.drive_labels, self.ctx.drive_statuses()):
            if not ds.mounted:
                lbl.setObjectName("DriveBad")
                lbl.setText(T.DRIVE_NOT_MOUNTED.format(d=ds.spec.display))
            elif ds.read_only:
                lbl.setObjectName("DriveWarn")
                lbl.setText(T.DRIVE_READ_ONLY.format(d=ds.spec.display))
            else:
                lbl.setObjectName("DriveOk")
                lbl.setText(f"● {ds.spec.display}")
            lbl.setToolTip(ds.message)
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

    # ================================================================== #
    # Aksiyonlar
    # ================================================================== #
    # ------------------------------------------------------------------ #
    # 🎉 Yenilikler
    # ------------------------------------------------------------------ #
    def _maybe_show_whatsnew(self) -> None:
        from .. import __version__, whatsnew

        if not self.isVisible():  # tepside (ör. sessiz güncellemeden sonra): pencere açılınca göster
            QTimer.singleShot(5000, self._maybe_show_whatsnew)
            return

        releases = whatsnew.pending(self.ctx.data_dir, __version__, first_run=not self.ctx.settings.setup_done)
        if releases:
            self.show_whatsnew(releases)

    def show_whatsnew(self, releases: list | None = None) -> None:
        from .. import __version__, whatsnew
        from .whatsnew_dialog import WhatsNewDialog

        if not releases:
            releases = list(whatsnew.RELEASES)
        WhatsNewDialog(self, releases).exec()
        whatsnew.mark_seen(self.ctx.data_dir, __version__)

    # ------------------------------------------------------------------ #
    # 📣 Duyurular (website/announcement.json) — sürümden bağımsız tek seferlik mesaj
    # ------------------------------------------------------------------ #
    announcement_ready = Signal(object)

    def _check_announcement(self) -> None:
        import threading

        from ..core import announce
        from ..i18n import get_language

        if not getattr(self, "_ann_connected", False):
            self.announcement_ready.connect(self._show_announcement)
            self._ann_connected = True
        data_dir, lang = self.ctx.data_dir, get_language()
        threading.Thread(target=lambda: self.announcement_ready.emit(announce.pending(data_dir, lang)),
                         daemon=True, name="announce").start()

    def _show_announcement(self, ann) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from ..core import announce

        if ann is None:
            return
        if not self.isVisible():  # tepside: kısa bildirim, pencere açılınca tam metin
            self.notify(ann.title or T.ANN_TITLE, ann.message)
            QTimer.singleShot(5000, lambda: self._show_announcement(ann))
            return
        announce.mark_seen(self.ctx.data_dir, ann.id)
        box = QMessageBox(self)
        box.setWindowTitle(T.ANN_TITLE)
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(f"<b>{html.escape(ann.title)}</b>" if ann.title else T.ANN_TITLE)
        box.setInformativeText(html.escape(ann.message).replace("\n", "<br>"))
        open_btn = box.addButton(T.ANN_OPEN, QMessageBox.ButtonRole.AcceptRole) if ann.url else None
        box.addButton(T.ANN_CLOSE, QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if open_btn is not None and box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl(ann.url))

    def request_start(self, item_id: str, force_preview: bool = False) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        if self.ctx.runner.is_running(item_id):
            self.statusBar().showMessage(T.MSG_ALREADY_RUNNING.format(n=item.name), 4000)
            return
        if not force_preview and not self.dry_run and hasattr(self, "_v16") and not self.prelaunch_ok(item_id):
            return  # süre sınırı / internet / bağımlılık bekleniyor
        check = self.ctx.check(item)
        try:
            plan = self.ctx.plan(item)
        except LauncherError as err:
            show_error(self, item.name, err)
            return

        if self.dry_run or force_preview:
            note = "" if check.ok else T.DLG_NOT_STARTABLE_NOTE.format(s=check.status.label, m=check.message)
            dlg = PlanDialog(self, plan, allow_run=not self.dry_run and check.ok, note=note)
            self.log_panel.append(item_id, "info", T.MSG_PREVIEW_SHOWN)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
        elif not check.ok:
            box = show_error(self, item.name, LauncherError(
                T.DLG_CANNOT_START.format(name=item.name),
                T.DLG_STATUS_LINE.format(s=check.status.label, m=check.message),
                getattr(T, _STATUS_HINTS[check.status]) if check.status in _STATUS_HINTS else "",
                code=check.status.value,
            ))
            self._maybe_show_log(box, item_id)
            return

        if plan.findings and self.ctx.settings.confirm_dangerous and not confirm_dangerous(self, plan):
            self.log_panel.append(item_id, "info", T.MSG_DANGER_DECLINED)
            return
        for w in plan.warnings:
            self.log_panel.append(item_id, "error", f"⚠ {w}")
        if hasattr(self, "_gm"):
            self._before_launch(item, plan)
        try:
            self.ctx.runner.launch(plan)
        except LauncherError as err:
            show_error(self, item.name, err)
            return
        self.cards[item_id].set_running(False, starting=True)

    def request_stop(self, item_id: str) -> None:
        if self.ctx.runner.stop(item_id):
            self.statusBar().showMessage(T.MSG_STOPPING.format(n=self.ctx.items_by_id[item_id].name), 4000)

    def request_mount(self, item_id: str) -> None:
        item = self.ctx.items_by_id.get(item_id)
        if item is None:
            return
        check = self.ctx.check(item)
        spec = check.unmounted_drive
        argv = mount_command(spec, self.ctx.os_name) if spec else None
        if spec is None or argv is None:
            QMessageBox.information(self, T.DLG_MOUNT_TITLE,
                                    T.DLG_MOUNT_MANUAL)
            return
        answer = QMessageBox.question(
            self, T.DLG_MOUNT_TITLE,
            T.DLG_MOUNT_TEXT.format(drive=spec.display, cmd=" ".join(argv)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.log_panel.show_item(SYSTEM_LOG_ID)
        self.ctx.runner.run_utility(f"mount:{spec.name}", argv)

    def _on_utility_done(self, key: str, rc: int, text: str) -> None:
        if key == "clock":
            if rc == 0:
                QMessageBox.information(self, T.CLOCK_TITLE, T.CLOCK_DONE)
            else:
                show_error(self, T.CLOCK_TITLE, LauncherError(T.CLOCK_FAILED, text or f"exit {rc}"))
            return
        if key == "fast-startup":
            if rc == 0:
                QMessageBox.information(self, T.FS_TITLE, T.FS_DONE)
            else:
                show_error(self, T.FS_TITLE, system.explain_fast_startup_failure(rc))
            return
        if key == "reboot":
            if rc != 0:
                if self.ctx.os_name == "windows":
                    err = explain_windows_result(rc, getattr(self, "_reboot_err_file", Path("-")))
                else:
                    err = LauncherError(T.BOOT_FAILED, text or f"exit {rc}",
                                        T.BOOT_FAILED_HINT, code="reboot")
                if err:
                    show_error(self, T.BOOT_TITLE, err)
            return
        if not key.startswith("mount:"):
            return
        name = key.split(":", 1)[1]
        spec = self.ctx.settings.drives.get(name)
        label = spec.display if spec else name
        if rc == 0:
            self.statusBar().showMessage(T.MSG_MOUNTED.format(d=label), 6000)
        else:
            show_error(self, label, LauncherError(
                T.DLG_MOUNT_FAILED,
                text or f"udisksctl exit code {rc}",
                T.DLG_MOUNT_FAILED_HINT,
                code="mount_failed",
            ))
        self._refresh_statuses()

    def show_log(self, item_id: str) -> None:
        self.log_toggle.setChecked(True)
        self.log_panel.show_item(item_id)

    # ================================================================== #
    # Klavye olayları
    # ================================================================== #

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and obj in (self.scroll, self.search):
            if self.handle_nav_key(event):
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if not self.handle_nav_key(event):
            super().keyPressEvent(event)

    def _safe_open(self, path: str) -> None:
        try:
            open_path(path, self.ctx.os_name)
        except OSError as exc:
            self.statusBar().showMessage(T.MSG_OPEN_FAILED.format(p=path, e=exc), 6000)

    def _set_dry_run(self, on: bool) -> None:
        self.dry_run = on
        self.dry_banner.setVisible(on)
        for card in self.cards.values():
            card.set_dry_run(on)
        self._log_system(T.MSG_DRY_ON if on else T.MSG_DRY_OFF)

    # ================================================================== #
    # Süreç motoru sinyalleri
    # ================================================================== #
    def _on_status(self, item_id: str, status_value: str, message: str) -> None:
        card = self.cards.get(item_id)
        if card is None:
            return
        status = Status(status_value)
        if status == Status.STARTING:
            card.set_running(False, starting=True)
        elif status == Status.RUNNING:
            card.set_running(True)
            card.set_external(None)
            if hasattr(self, "_run_started"):
                self._run_started[item_id] = time.monotonic()
            self._health.pop(item_id, None)  # yeni süreç: sağlık kontrolü baştan (bekleme süresiyle)
        else:
            card.set_running(False)
            card.set_usage(None)
            if hasattr(self, "_run_started"):
                self._run_started.pop(item_id, None)  # süre history'ye yazıldı; tekrar sayılmasın
            card.set_health(None)
            self._health.pop(item_id, None)
            if item_id in self._pending_restart:
                self._pending_restart.discard(item_id)
                QTimer.singleShot(1500, lambda i=item_id: self.request_start(i))
            card.set_runtime_error(message if status == Status.ERROR else None)
            item = self.ctx.items_by_id.get(item_id)
            if item:
                card.set_check(self.ctx.check(item))
            card.set_stats(self.ctx.history.get(item_id), self.play_info(item_id))
            self._refresh_recent()
        name = self.ctx.items_by_id[item_id].name if item_id in self.ctx.items_by_id else item_id
        if message:
            self.statusBar().showMessage(T.STATUS_LINE.format(n=name, s=status.label, m=message), 6000)
        self._update_subtitle()
        if self.ctx.groups:
            self._refresh_groups()

    def _on_error(self, item_id: str, err: LauncherError) -> None:
        name = self.ctx.items_by_id[item_id].name if item_id in self.ctx.items_by_id else item_id
        self.notify(name, err.title, error=True)
        item = self.ctx.items_by_id.get(item_id)
        profile = item.profile_for(self.ctx.os_name) if item else None
        if err.code == "exit_code" and profile and profile.restart_on_crash and self._restarts.get(item_id, 0) < 3:
            # Çöktü → sessizce yeniden başlat (en fazla 3 kez)
            self._restarts[item_id] = self._restarts.get(item_id, 0) + 1
            self._pending_restart.add(item_id)
            self.log_panel.append(item_id, "error", T.MON_CRASH_RESTART.format(n=self._restarts[item_id]))
            return
        box = show_error(self, name, err, modal=False)
        self._maybe_show_log(box, item_id)

    def _maybe_show_log(self, box: QMessageBox, item_id: str) -> None:
        log_btn = box.property("log_button")

        def clicked(btn) -> None:
            if btn is log_btn:
                self.show_log(item_id)

        if box.isVisible():  # modal olmayan pencere
            box.buttonClicked.connect(clicked)
            self._open_boxes.append(box)
            box.finished.connect(lambda *_: self._open_boxes.remove(box) if box in self._open_boxes else None)
        else:
            clicked(box.clickedButton())

    # ================================================================== #
    # Yapılandırma yeniden yükleme
    # ================================================================== #
    def _hash_config(self) -> bytes:
        h = hashlib.sha256()
        for p in (self.ctx.config.apps_path, self.ctx.config.settings_path):
            try:
                h.update(p.read_bytes())
            except OSError:
                h.update(b"-")
        return h.digest()

    def _watch_config(self) -> None:
        paths = [str(self.ctx.config.apps_path), str(self.ctx.config.settings_path), str(self.ctx.config.config_dir)]
        missing = [p for p in paths if os.path.exists(p) and p not in self.watcher.files() + self.watcher.directories()]
        if missing:
            self.watcher.addPaths(missing)

    def _on_config_changed(self) -> None:
        self._watch_config()  # atomik kaydetmede dosya izlemeden düşebilir
        new_hash = self._hash_config()
        if new_hash == self._config_hash:
            return
        self._log_system(T.MSG_CONFIG_CHANGED)
        self.reload_config()

    def reload_config(self) -> None:
        report = self.ctx.reload()
        self._config_hash = self._hash_config()
        self.refresh_timer.setInterval(int(self.ctx.settings.status_refresh_seconds * 1000))
        self.hidden_btn.blockSignals(True)
        self.hidden_btn.setChecked(not self.ctx.settings.hide_unsupported)
        self.hidden_btn.blockSignals(False)
        self._apply_dualboot()
        self._apply_remote()
        if hasattr(self, "_gm"):
            self._apply_play_settings()
        if hasattr(self, "_more_sig"):
            self._apply_more_settings()
        self._populate()
        self._show_report(report)
        self.statusBar().showMessage(T.STATUS_CONFIG_RELOADED.format(n=len(self.ctx.items)), 4000)

    def _show_report(self, report, initial: bool = False) -> None:
        errors, warnings = report.errors, report.warnings
        for e in errors:
            self.log_panel.append(SYSTEM_LOG_ID, "error", e)
        for w in warnings:
            self.log_panel.append(SYSTEM_LOG_ID, "info", f"⚠ {w}")
        if errors or report.apps.read_only:
            src = (errors[0] if errors else warnings[0]).splitlines()
            first = " ".join(line.strip() for line in src[:2])
            if len(first) > 220:
                first = first[:217] + "…"
            more = T.ALERT_MORE.format(n=len(errors) + len(warnings) - 1) if len(errors) + len(warnings) > 1 else ""
            self.alert_label.setText(f"⚠ {first}{more}")
            self.alert_bar.show()
        elif warnings:
            self.alert_label.setText(f"ℹ {warnings[0].splitlines()[0]}")
            self.alert_bar.show()
        else:
            self.alert_bar.hide()

    def _show_report_details(self) -> None:
        r = self.ctx.last_report
        show_messages(self, T.DLG_CONFIG_PROBLEMS, r.errors, r.warnings)

    def _log_system(self, text: str) -> None:
        self.log_panel.append(SYSTEM_LOG_ID, "info", text)
        log.info(text)

    # ================================================================== #
    # Kapanış
    # ================================================================== #

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.tray is not None and self.ctx.settings.minimize_to_tray and not self._quitting:
            # Kapat → tepsiye küçült (çalışan uygulamalar ve otomatik görevler devam eder)
            event.ignore()
            self.hide()
            if not getattr(self, "_tray_hint_shown", False):
                self._tray_hint_shown = True
                self.tray.showMessage(T.WINDOW_TITLE, T.TRAY_HINT, QSystemTrayIcon.MessageIcon.Information, 4000)
            return
        running = self.ctx.runner.running_ids()
        if not running:
            event.accept()
            return
        names = "\n".join(f"  • {self.ctx.items_by_id[i].name}" for i in running if i in self.ctx.items_by_id)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(T.DLG_QUIT_TITLE)
        box.setText(T.DLG_QUIT_TEXT.format(n=len(running), names=names))
        box.setInformativeText(T.DLG_QUIT_INFO)
        stop = box.addButton(T.DLG_QUIT_STOP, QMessageBox.ButtonRole.DestructiveRole)
        leave = box.addButton(T.DLG_QUIT_LEAVE, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(T.DLG_CANCEL, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is stop:
            self.ctx.runner.stop_all(wait=True)
            event.accept()
        elif clicked is leave:
            event.accept()
        else:
            event.ignore()
