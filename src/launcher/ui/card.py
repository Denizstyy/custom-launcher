"""Uygulama kartı: ad, kategori, etiketler, canlı durum, istatistikler ve aksiyonlar."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import QMimeData, QPoint, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QContextMenuEvent, QDrag, QDragEnterEvent, QDropEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
)

from .. import strings as T
from ..core.history import ItemStats
from ..core.models import CATEGORY_ICONS, AppItem, Status, category_label
from ..core.platform import CheckResult
from .icons import item_pixmap

_MIME = "application/x-custom-launcher-item"

CARD_WIDTH = 326
CARD_HEIGHT = 244

# QSS seçicileri için ASCII kategori anahtarları (#Card[cat="oyun"] …)
CATEGORY_KEYS = {"Oyun": "oyun", "Araç": "arac", "Proje": "proje", "Sunucu": "sunucu", "Script": "script", "Web": "web"}


def _fmt_duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return T.DUR_SEC.format(n=seconds)
    minutes = seconds // 60
    hours, minutes = divmod(minutes, 60)
    return T.DUR_HOUR.format(h=hours, m=minutes) if hours else T.DUR_MIN.format(m=minutes)


def _fmt_ago(dt: datetime | None) -> str:
    if dt is None:
        return T.AGO_NEVER
    delta = (datetime.now() - dt).total_seconds()
    if delta < 60:
        return T.AGO_NOW
    if delta < 3600:
        return T.AGO_MIN.format(n=int(delta // 60))
    if delta < 86400:
        return T.AGO_HOUR.format(n=int(delta // 3600))
    if delta < 7 * 86400:
        return T.AGO_DAY.format(n=int(delta // 86400))
    return dt.strftime("%d.%m.%Y")


class AppCard(QFrame):
    start_requested = Signal(str)
    stop_requested = Signal(str)
    mount_requested = Signal(str)
    log_requested = Signal(str)
    config_requested = Signal(str)
    favorite_toggled = Signal(str, bool)
    preview_requested = Signal(str)
    open_folder_requested = Signal(str)
    edit_requested = Signal(str)
    duplicate_requested = Signal(str)
    delete_requested = Signal(str)
    drop_requested = Signal(str, str)   # taşınan öğe, önüne bırakılan öğe
    select_toggled = Signal(str)        # Ctrl+tık: çoklu seçim
    activated = Signal(str)             # çift tık: çalışıyorsa öne getir, değilse başlat
    focus_requested = Signal(str)       # sağ tık → pencereyi öne getir
    cover_requested = Signal(str)
    saves_backup_requested = Signal(str)
    saves_restore_requested = Signal(str)
    share_requested = Signal(str)       # 🔗 bağlantı / QR ile paylaş
    controller_requested = Signal(str)  # 🎮 kontrolcü profili seç
    perf_requested = Signal(str)        # 📈 son oturumun performans özeti

    # Ana pencere tarafından atanır: öğenin aktif OS'teki çözülmüş hedefi (exe ikonu için)
    resolve_target: Callable[[AppItem], str | None] | None = None
    os_name: str = "linux"
    drag_enabled: bool = False

    def __init__(self, item: AppItem):
        super().__init__()
        self.setObjectName("Card")
        self.setFixedSize(QSize(CARD_WIDTH, CARD_HEIGHT))
        self.item = item
        self._check = CheckResult(Status.READY)
        self._running = False
        self._starting = False
        self._runtime_error: str | None = None
        self._dry_run = False
        self._view = "grid"
        self._list_width = 0
        self._width = 0
        self._drag_start: QPoint | None = None
        self.setAcceptDrops(True)
        self._build()
        self.set_item(item)

    # ------------------------------------------------------------------ #
    def _build(self) -> None:
        root = QVBoxLayout(self)
        self.root_layout = root
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.icon_label = QLabel()
        self.icon_label.setObjectName("IconTile")
        self.icon_label.setFixedSize(42, 42)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel()
        self.title.setObjectName("CardTitle")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.star = QToolButton()
        self.star.setObjectName("StarButton")
        self.star.setText("★")
        self.star.setCheckable(True)
        self.star.setToolTip(T.FAV_TIP)
        self.star.setCursor(Qt.CursorShape.PointingHandCursor)
        self.star.clicked.connect(lambda checked: self.favorite_toggled.emit(self.item.id, checked))
        top.addWidget(self.icon_label)
        top.addWidget(self.title, 1)
        top.addWidget(self.star)
        root.addLayout(top)

        chips = QHBoxLayout()
        chips.setSpacing(4)
        self.category_chip = QLabel()
        self.category_chip.setObjectName("CategoryChip")
        chips.addWidget(self.category_chip)
        self.tag_labels: list[QLabel] = []
        self.chips_layout = chips
        chips.addStretch(1)
        root.addLayout(chips)

        self.desc = QLabel()
        self.desc.setObjectName("CardDesc")
        self.desc.setWordWrap(True)
        self.desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.desc.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        root.addWidget(self.desc, 1)

        status_row = QHBoxLayout()
        status_row.setSpacing(6)
        self.status_badge = QLabel()
        self.status_badge.setObjectName("StatusBadge")
        self.health_badge = QLabel()
        self.health_badge.setObjectName("HealthBadge")
        self.health_badge.hide()
        self.usage = QLabel()
        self.usage.setObjectName("CardUsage")
        self.usage.hide()
        self.external_badge = QLabel()
        self.external_badge.setObjectName("ExternalBadge")
        self.external_badge.hide()
        self.protondb_badge = QLabel()
        self.protondb_badge.setObjectName("ProtonBadge")
        self.protondb_badge.hide()
        status_row.addWidget(self.status_badge)
        status_row.addWidget(self.health_badge)
        status_row.addWidget(self.external_badge)
        status_row.addWidget(self.protondb_badge)
        self.info_badge = QLabel()          # ⬆ güncelleme · ⏱ HLTB · 🏆 başarım
        self.info_badge.setObjectName("InfoBadge")
        self.info_badge.hide()
        status_row.addWidget(self.info_badge)
        status_row.addStretch(1)
        status_row.addWidget(self.usage)
        root.addLayout(status_row)

        self.meta = QLabel()
        self.meta.setObjectName("CardMeta")
        root.addWidget(self.meta)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.primary = QPushButton(T.BTN_START)
        self.primary.setObjectName("Primary")
        self.primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary.clicked.connect(self._on_primary)
        self.log_btn = QPushButton(T.BTN_LOG)
        self.log_btn.clicked.connect(lambda: self.log_requested.emit(self.item.id))
        self.cfg_btn = QPushButton(T.BTN_CONFIG)
        self.cfg_btn.setToolTip(T.BTN_CONFIG_TIP)
        self.cfg_btn.setFixedWidth(38)
        self.cfg_btn.clicked.connect(lambda: self.config_requested.emit(self.item.id))
        actions.addWidget(self.primary, 1)
        actions.addWidget(self.log_btn)
        actions.addWidget(self.cfg_btn)
        root.addLayout(actions)
        self.top_layout, self.status_layout, self.actions_layout = top, status_row, actions
        self.chips_layout_box = chips
        # Rozetler satır yüksekliğince uzamasın (özellikle liste görünümünde)
        for w in (self.category_chip, self.status_badge, self.health_badge, self.usage):
            w.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    # ------------------------------------------------------------------ #
    def set_item(self, item: AppItem) -> None:
        self.item = item
        target = AppCard.resolve_target(item) if AppCard.resolve_target else None
        pix = item_pixmap(item.icon, target, 42, AppCard.os_name)
        if pix is not None:
            self.icon_label.setText("")
            self.icon_label.setPixmap(pix)
            # Kapak / resim ikonunda üzerine gelince büyük önizleme (#9)
            if item.icon and ("/" in item.icon or "\\" in item.icon):
                url = QUrl.fromLocalFile(os.path.expandvars(os.path.expanduser(item.icon))).toString()
                self.icon_label.setToolTip(f'<img src="{url}" width="200">')
        else:
            self.icon_label.setToolTip("")
            self.icon_label.setPixmap(QPixmap())
            emoji = item.icon if item.icon and len(item.icon) <= 3 else None
            self.icon_label.setText(emoji or CATEGORY_ICONS.get(item.category, "•"))
        self.title.setText(item.name)
        self.title.setToolTip(item.name + "\n" + T.ID_TIP.format(i=item.id))
        self.star.setChecked(item.favorite)
        self.setProperty("favorite", "true" if item.favorite else "false")
        self.category_chip.setText(category_label(item.category))
        for lbl in self.tag_labels:
            self.chips_layout.removeWidget(lbl)
            lbl.deleteLater()
        self.tag_labels = []
        tags = list(item.tags)
        if item.vr and not any(t.casefold() == "vr" for t in tags):
            tags.insert(0, "vr")
        for tag in tags[:3]:
            lbl = QLabel("🥽 VR" if tag.casefold() == "vr" else f"#{tag}")
            lbl.setObjectName("TagChip")
            lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self.chips_layout.insertWidget(self.chips_layout.count() - 1, lbl)
            self.tag_labels.append(lbl)
        if len(tags) > 3:
            more = QLabel(f"+{len(tags) - 3}")
            more.setObjectName("TagChip")
            more.setToolTip(", ".join(tags))
            self.chips_layout.insertWidget(self.chips_layout.count() - 1, more)
            self.tag_labels.append(more)
        self.desc.setText(item.description or "—")
        self.desc.setToolTip(item.description)
        self.setProperty("cat", CATEGORY_KEYS.get(item.category, "arac"))
        # Özellik seçicileri (#Card[cat=…] #IconTile) alt widget'larda da yeniden uygulanmalı
        for w in (self, self.icon_label, self.category_chip):
            self._repolish(w)
        if self._view != "grid":  # yeni etiket rozetleri görünüm moduna uysun
            self.set_view(self._view, self._list_width, self._width)

    def set_check(self, check: CheckResult) -> None:
        self._check = check
        self._refresh()

    def set_running(self, running: bool, starting: bool = False) -> None:
        self._running = running
        self._starting = starting
        if running or starting:
            self._runtime_error = None
        self._refresh()

    def set_runtime_error(self, message: str | None) -> None:
        self._runtime_error = message
        self._refresh()

    def set_dry_run(self, on: bool) -> None:
        self._dry_run = on
        self._refresh()

    def set_stats(self, stats: ItemStats, play=None) -> None:
        """play: playtime.PlayInfo (Steam kaydı dahil) — varsa oynama süresi ve son oynanma gösterilir."""
        from ..core.playtime import format_hours
        from ..i18n import get_language

        steam = play is not None and play.from_steam
        if stats.count == 0 and not steam:
            self.meta.setText(T.STATS_NEVER)
            self.meta.setToolTip("")
            return
        if stats.count == 0 or steam:
            parts = [T.PLAY_TOTAL.format(d=format_hours(play.seconds, get_language())), _fmt_ago(play.last_played)]
            if play.recent_minutes:
                parts.append(T.PLAY_RECENT.format(d=format_hours(play.recent_minutes * 60, get_language())))
            if stats.count:
                parts.append(T.STATS_COUNT.format(n=stats.count))
            self.meta.setText(" · ".join(parts))
            self.meta.setToolTip(T.PLAY_TIP.format(
                d=format_hours(play.seconds, get_language()),
                l=play.last_played.strftime("%d.%m.%Y %H:%M") if play.last_played else "-",
                r=format_hours(play.recent_minutes * 60, get_language()) if play.recent_minutes else "-"))
            return
        parts = [T.STATS_COUNT.format(n=stats.count), _fmt_ago(stats.last_run_dt)]
        if stats.avg_launch_ms is not None:
            parts.append(T.STATS_STARTUP.format(s=stats.avg_launch_ms / 1000))
        if stats.total_runtime_s >= 1:
            parts.append(T.STATS_TOTAL.format(d=_fmt_duration(stats.total_runtime_s)))
        self.meta.setText(" · ".join(parts))
        self.meta.setToolTip(T.STATS_TIP.format(
            c=stats.count,
            l=stats.last_run_dt.strftime("%d.%m.%Y %H:%M") if stats.last_run_dt else "-",
            m=stats.last_launch_ms or 0,
            t=_fmt_duration(stats.total_runtime_s),
            e=stats.last_exit_code if stats.last_exit_code is not None else "-",
            f=stats.failures,
        ))

    # ------------------------------------------------------------------ #
    def _effective(self) -> tuple[Status, str]:
        if self._starting:
            return Status.STARTING, Status.STARTING.label
        if self._running:
            return Status.RUNNING, Status.RUNNING.label
        if self._runtime_error and self._check.status == Status.READY:
            return Status.ERROR, self._runtime_error
        return self._check.status, self._check.message

    def _refresh(self) -> None:
        status, message = self._effective()
        self.status_badge.setText(f"● {status.label}")
        self.status_badge.setProperty("status", status.value)
        tip = message
        if self._check.warnings:
            tip += "\n\n⚠ " + "\n⚠ ".join(self._check.warnings)
            if status == Status.READY:
                self.status_badge.setText(f"● {status.label}  ⚠")
        self.status_badge.setToolTip(tip.strip())
        self._repolish(self.status_badge)

        btn = self.primary
        if status in (Status.RUNNING, Status.STARTING):
            btn.setText(T.BTN_STOP)
            btn.setObjectName("Danger")
            btn.setEnabled(True)
            btn.setToolTip("")
        elif status == Status.UNMOUNTED and self._check.unmounted_drive and self._check.unmounted_drive.device:
            btn.setText(T.BTN_MOUNT)
            btn.setObjectName("Mount")
            btn.setEnabled(True)
            btn.setToolTip(message)
        else:
            startable = self._check.status == Status.READY
            btn.setText(T.BTN_PREVIEW if self._dry_run else T.BTN_START)
            btn.setObjectName("Primary")
            # Dry-run'da hatalı öğe de önizlenebilir (neyin çalışacağını görmek için).
            btn.setEnabled(startable or (self._dry_run and self._check.status != Status.NO_PROFILE))
            btn.setToolTip("" if startable else message)
        self._repolish(btn)

    def _on_primary(self) -> None:
        status, _ = self._effective()
        if status in (Status.RUNNING, Status.STARTING):
            self.stop_requested.emit(self.item.id)
        elif self.primary.objectName() == "Mount":
            self.mount_requested.emit(self.item.id)
        else:
            self.start_requested.emit(self.item.id)

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.addAction(T.MENU_EDIT, lambda: self.edit_requested.emit(self.item.id))
        menu.addAction(T.MENU_DUPLICATE, lambda: self.duplicate_requested.emit(self.item.id))
        menu.addSeparator()
        menu.addAction(T.MENU_PREVIEW, lambda: self.preview_requested.emit(self.item.id))
        if self._running:
            menu.addAction(T.MENU_FOCUS, lambda: self.focus_requested.emit(self.item.id))
        menu.addAction(T.MENU_COVER, lambda: self.cover_requested.emit(self.item.id))
        if self.item.saves:
            menu.addAction(T.MENU_SAVES_BACKUP, lambda: self.saves_backup_requested.emit(self.item.id))
            menu.addAction(T.MENU_SAVES_RESTORE, lambda: self.saves_restore_requested.emit(self.item.id))
        menu.addAction(T.MENU_OPEN_FOLDER, lambda: self.open_folder_requested.emit(self.item.id))
        menu.addAction(T.SH_MENU, lambda: self.share_requested.emit(self.item.id))
        menu.addAction(T.PF_MENU, lambda: self.perf_requested.emit(self.item.id))
        menu.addAction(T.CP_MENU, lambda: self.controller_requested.emit(self.item.id))
        menu.addSeparator()
        fav = menu.addAction(T.FAV_REMOVE if self.item.favorite else T.FAV_ADD)
        fav.triggered.connect(lambda: self.favorite_toggled.emit(self.item.id, not self.item.favorite))
        menu.addAction(T.BTN_LOG, lambda: self.log_requested.emit(self.item.id))
        menu.addAction(T.OPEN_ITEM_CONFIG, lambda: self.config_requested.emit(self.item.id))
        menu.addSeparator()
        menu.addAction(T.MENU_DELETE, lambda: self.delete_requested.emit(self.item.id))
        menu.exec(event.globalPos())

    # ------------------------------------------------------------------ #
    # Canlı bilgiler (kaynak kullanımı, sunucu sağlığı)
    # ------------------------------------------------------------------ #
    def set_usage(self, text: str | None) -> None:
        self.usage.setVisible(bool(text) and self._view != "compact")
        self.usage.setText(text or "")

    def set_external(self, pid: int | None) -> None:
        """Launcher dışında açılmış bir kopyası çalışıyorsa rozet gösterir (#33)."""
        self.external_badge.setVisible(pid is not None and not self._running)
        if pid is not None:
            self.external_badge.setText(T.EXT_BADGE)
            self.external_badge.setToolTip(T.EXT_TIP.format(p=pid))

    def set_protondb(self, tier: str | None) -> None:
        """ProtonDB uyumluluk rozeti (#49)."""
        if not tier or tier in ("unknown", "pending"):
            self.protondb_badge.hide()
            return
        label = {"platinum": T.PDB_PLATINUM, "gold": T.PDB_GOLD, "silver": T.PDB_SILVER,
                 "bronze": T.PDB_BRONZE, "borked": T.PDB_BORKED, "native": T.PDB_NATIVE}.get(tier, tier)
        self.protondb_badge.setText(label)
        self.protondb_badge.setProperty("tier", tier)
        self.protondb_badge.setToolTip(T.PDB_TIP)
        self.protondb_badge.show()
        self._repolish(self.protondb_badge)

    def set_info(self, update: str | None = None, hltb=None, ach=None, played_h: float | None = None) -> None:
        """Mağaza bilgisi rozeti: Steam güncellemesi, HowLongToBeat süresi, başarım yüzdesi."""
        parts, tips = [], []
        if update == "update":
            parts.append("⬆")
            tips.append(T.INFO_UPDATE)
        elif update == "updating":
            parts.append("⬇")
            tips.append(T.INFO_UPDATING)
        if hltb is not None and hltb.main:
            parts.append(f"⏱ {hltb.main:g}{T.INFO_H}")
            tips.append(T.INFO_HLTB.format(m=hltb.main, e=hltb.extra, c=hltb.complete,
                                           p=f"{played_h:.1f}" if played_h is not None else "-"))
        if ach is not None and ach.total:
            parts.append(f"🏆 {ach.percent}%")
            tips.append(T.INFO_ACH.format(d=ach.done, t=ach.total))
        if not parts:
            self.info_badge.hide()
            return
        self.info_badge.setText(" ".join(parts))
        self.info_badge.setToolTip("\n".join(tips))
        self.info_badge.setProperty("update", "true" if update else "false")
        self.info_badge.show()
        self._repolish(self.info_badge)

    def set_health(self, state: str | None, tooltip: str = "") -> None:
        """state: 'ok' | 'bad' | 'wait' | None"""
        if state is None:
            self.health_badge.hide()
            return
        self.health_badge.setText({"ok": T.HEALTH_OK, "bad": T.HEALTH_BAD, "wait": T.HEALTH_WAIT}[state])
        self.health_badge.setProperty("health", state)
        self.health_badge.setToolTip(tooltip)
        self.health_badge.show()
        self._repolish(self.health_badge)

    # ------------------------------------------------------------------ #
    # Görünüm modları: grid (varsayılan) / compact / list
    # ------------------------------------------------------------------ #
    def set_view(self, mode: str, list_width: int = 0, width: int = 0) -> None:
        self._view = mode
        self._list_width = list_width
        self._width = width or self._width
        is_list, is_compact = mode == "list", mode == "compact"
        self.root_layout.setDirection(QBoxLayout.Direction.LeftToRight if is_list else QBoxLayout.Direction.TopToBottom)
        for w in [self.category_chip, *self.tag_labels]:
            w.setVisible(not is_compact)
        self.desc.setVisible(not is_compact)
        self.desc.setWordWrap(not is_list)
        v_align = Qt.AlignmentFlag.AlignVCenter if is_list else Qt.AlignmentFlag.AlignTop
        self.desc.setAlignment(v_align | Qt.AlignmentFlag.AlignLeft)
        for lay in (self.chips_layout_box, self.status_layout):
            lay.setAlignment(Qt.AlignmentFlag.AlignVCenter if is_list else Qt.AlignmentFlag(0))
        self.meta.setVisible(mode == "grid")
        self.log_btn.setVisible(not is_compact)
        self.cfg_btn.setVisible(not is_compact)
        self.title.setMinimumWidth(170 if is_list else 0)
        if is_list:
            self.setFixedSize(QSize(max(list_width, 600), 74))
            self.root_layout.setContentsMargins(14, 8, 14, 8)
            self.root_layout.setSpacing(14)
            self.primary.setFixedWidth(130)
        elif is_compact:
            self.setFixedSize(QSize(self._width if self._width else 236, 148))
            self.root_layout.setContentsMargins(14, 12, 14, 12)
            self.root_layout.setSpacing(8)
            self.primary.setMinimumWidth(0)
            self.primary.setMaximumWidth(16777215)
        else:
            self.setFixedSize(QSize(self._width if self._width else CARD_WIDTH, CARD_HEIGHT))
            self.root_layout.setContentsMargins(16, 14, 16, 14)
            self.root_layout.setSpacing(7)
            self.primary.setMinimumWidth(0)
            self.primary.setMaximumWidth(16777215)
        self.usage.setVisible(bool(self.usage.text()) and not is_compact)

    # ------------------------------------------------------------------ #
    # Sürükle-bırak ile elle sıralama
    # ------------------------------------------------------------------ #
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier):
                self.select_toggled.emit(self.item.id)
                return
            self._drag_start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.item.id)
        super().mouseDoubleClickEvent(event)

    def set_selected(self, on: bool) -> None:
        self.setProperty("selected", "true" if on else "false")
        self._repolish(self)

    def set_focused(self, on: bool) -> None:
        self.setProperty("focused", "true" if on else "false")
        self._repolish(self)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if (AppCard.drag_enabled and self._drag_start is not None
                and (event.position().toPoint() - self._drag_start).manhattanLength() > QApplication.startDragDistance()):
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(_MIME, self.item.id.encode())
            drag.setMimeData(mime)
            drag.setPixmap(self.grab().scaledToWidth(min(self.width(), 260), Qt.TransformationMode.SmoothTransformation))
            self._drag_start = None
            drag.exec(Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if AppCard.drag_enabled and event.mimeData().hasFormat(_MIME):
            event.acceptProposedAction()
            self.setProperty("dropTarget", "true")
            self._repolish(self)

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.setProperty("dropTarget", "false")
        self._repolish(self)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.setProperty("dropTarget", "false")
        self._repolish(self)
        src = bytes(event.mimeData().data(_MIME)).decode()
        if src and src != self.item.id:
            self.drop_requested.emit(src, self.item.id)
        event.acceptProposedAction()

    @staticmethod
    def _repolish(widget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)
